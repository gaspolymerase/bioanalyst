"""request_package: the model asks the scientist to add a Python package from PyPI for a custom step (extensions.py
keeps it out of the app's environment). Offered only in interactive analyses (tools.INTERACTIVE_TOOLS: batch runs and
the evaluation never see it) and only when the lab allows it (agent.extra_packages, default ask) and custom steps are
on. Auto mode has no one to approve, so it refuses there too.

The approval is a review card (kind "package": name, exact version, the reason, the PyPI page, the licence and summary
when PyPI answers). Approve installs the run's approved set into <home>/environments/extensions/<sha>/ and records it
(environment.json, the custom steps' provenance and recipe, the methods, reproduce.py); decline is remembered, so the
same package is not asked for again in this analysis. A replay (revise, a new version) re-adds a package only when the
analysis it replays had it approved, at the same version.
"""

import json
from pathlib import Path

from . import extensions as X
from .tools import INTERACTIVE_TOOLS, ToolError, tool

HELP = ("The agent asks to add this package for a custom step, because no built-in tool or allowed package covers the "
        "analysis. Approve installs this exact version from PyPI into BenchAnalyst's separate extensions environment, "
        "never into the app's own; only custom steps can import it, and it is recorded with the analysis (version and "
        "hash), so a replay rebuilds the same set. Decline: the agent continues without it.")


def _source_approved(ws, name, version):
    """The approval of this package in the analysis a replay replays (its environment.json), or None."""
    src = getattr(ws, "replay_src", None)
    if not src:
        return None
    try:
        rec = json.loads((Path(src) / "environment.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    for e in ((rec.get("extensions") or {}).get("approved") or []):
        if X.norm(e.get("name")) == name and str(e.get("version")) == version:
            return e
    return None


@tool("Ask the scientist to add a Python package from PyPI for a custom step, when no built-in tool and no allowed "
      "package (numpy, pandas, scipy, statsmodels, scikit-learn, scikit-image, matplotlib) can do the analysis. Give "
      "the exact version and why it is needed. The scientist approves or declines on a card (name, version, licence, "
      "PyPI page). An approved package is installed into a separate extensions environment that only custom_step "
      "code can import (the built-in tools never use it); then import it in custom_step. Interactive analyses only.",
      {"name": {"type": "string", "description": "the package's name on PyPI"},
       "version": {"type": "string", "description": "one exact version, e.g. 1.4.2"},
       "reason": {"type": "string", "description": "what the custom step will compute with it, and why no built-in "
                                                    "tool covers that"}},
      ["name", "version", "reason"])
def request_package(ws, name, version, reason):
    from .custom_step import mode_of
    settings = getattr(ws, "settings", None) or {}
    if str(settings.get("agent.extra_packages") or "ask") == "off":
        raise ToolError("adding packages is turned off in this lab's settings (agent.extra_packages = off): use the "
                        "built-in tools and the allowed packages, or say in the report what could not be computed")
    if mode_of(settings) == "off":
        raise ToolError("custom steps are turned off in this lab's settings, so an extra package could not be used")
    try:
        name, version = X.check_request(name, version)
    except X.ExtensionError as e:
        raise ToolError(str(e)) from None
    reason = " ".join(str(reason or "").split())[:600]
    for e in X.approved(ws):                                  # asked again for what is already there
        if X.norm(e["name"]) == name and str(e["version"]) == version:
            env = getattr(ws, "extensions_env", None) or {}
            return {"approved": True, "name": name, "version": version, "already": True,
                    "import": env.get("modules", []), "note": "already approved in this analysis: import it in "
                                                             "custom_step's code"}
    src = _source_approved(ws, name, version)
    if src is not None:                                       # a replay of an analysis that had it approved
        try:
            got = X.approve(ws, {**src, "approved": src.get("approved") or "approved in the analysis replayed"},
                            installer=getattr(ws, "extensions_installer", None))
        except X.ExtensionError as e:
            raise ToolError(str(e)) from None
        return {"approved": True, "name": name, "version": version, "replayed": True, "import": got["modules"]}
    if not getattr(ws, "interactive", False) or getattr(ws, "review_handler", None) is None:
        raise ToolError("packages are added only in an interactive analysis, with the scientist's approval, and this "
                        "analysis runs without stopping (a batch run, an evaluation or Auto mode): use the built-in "
                        "tools and the allowed packages, or say in the report what needs the package")
    declined = getattr(ws, "declined_packages", None) or set()
    if name in declined:
        raise ToolError(f"the scientist declined {name} in this analysis: do not ask for it again; continue without "
                        "it and say in the report what could not be computed")
    info = X.pypi_info(name, version, fetch=getattr(ws, "pypi_fetch", None))
    from .tools_review import _ask
    request = {"kind": "package", "title": f"Add the Python package {name} {version}?", "name": name,
               "version": version, "reason": reason, "pypi": info["url"], "license": info["license"],
               "summary": info["summary"], "requires_python": info["requires_python"], "files": info["files"][:4],
               "pypi_error": info["error"], "help": HELP,
               "where": "BenchAnalyst's extensions environment (not the app's own), for custom steps only"}
    _, response = _ask(ws, request)
    if response is None:
        raise ToolError("nobody answered the package request: continue without it, and say in the report what needs it")
    if response["decision"] != "approve":
        ws.declined_packages = declined | {name}
        words = str(response.get("comment") or "").strip()
        return {"approved": False, "name": name, "version": version, "comment": words,
                "instruction": "The scientist declined this package: nothing was installed. Do not ask for it again; "
                               "continue with the built-in tools and the allowed packages, and say in the report what "
                               "could not be computed."}
    entry = {"name": name, "version": version, "license": info["license"], "url": info["url"], "reason": reason,
             "wheel_sha256": next((f["sha256"] for f in info["files"] if f.get("sha256")), None),
             "approved": "by the scientist", "comment": str(response.get("comment") or "").strip() or None}
    try:
        got = X.approve(ws, entry, installer=getattr(ws, "extensions_installer", None))
    except X.ExtensionError as e:
        raise ToolError(f"approved, but {e}") from None
    except Exception as e:  # noqa: BLE001 - the install failing (network, timeout) is said, nothing half-added
        raise ToolError(f"approved, but the install failed ({type(e).__name__}: {str(e)[:200]}); nothing was added")
    if ws.event_log:
        ws.event_log("package_added", name=name, version=version, license=info["license"], set=got["sha"][:12])
    return {"approved": True, "name": name, "version": version, "import": got["modules"],
            "installed": [{"name": d["name"], "version": d["version"]} for d in got["dists"]],
            "note": "Import it in custom_step's code (custom steps only; the built-in tools do not use it). It is "
                    "recorded with the analysis, so a replay rebuilds the same set."}


INTERACTIVE_TOOLS.add("request_package")
