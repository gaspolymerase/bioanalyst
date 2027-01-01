"""The AI shared with BioManager: biofamily-ai, in BioManager's repository, pinned here as the git submodule
vendor/biomanager (its packages/biofamily-ai; BioManager's docs/adr/0017 says why it is one package).

BioAnalyst uses two parts of it:
- biofamily_ai.cli: Claude Code and Codex, run with only BioAnalyst's tools over MCP (providers.CLIChatClient,
  mcp_bridge.py);
- biofamily_ai/ui: what the AI window draws (a reply's text, proposal cards for steps waiting for review, files
  going with a message), served at /app/ai/<file> (web.py).
The local model keeps its own path (agent.py, the openai client): the evaluation pins it (PROTOCOL.md).

Nothing is installed: the package is put on sys.path from the submodule (pyproject.toml and uv.lock are unchanged).
A checkout without the submodule (`git submodule update --init`) still analyses with the local model; Claude Code
and Codex then say what is missing.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "vendor" / "biomanager" / "packages" / "biofamily-ai"
MISSING = ("BioAnalyst's copy of BioManager's shared AI (vendor/biomanager) is missing: run "
           "`git submodule update --init` in the BioAnalyst folder")
# BioAnalyst's tools can run for hours (a cluster job, a large dataset); a CLI waits for one as long as that
TOOL_TIMEOUT_S = 24 * 3600

_configured = False


def available():
    return (PACKAGE / "biofamily_ai" / "__init__.py").is_file()


def load():
    """biofamily_ai, on sys.path and told BioAnalyst's names (once). RuntimeError(MISSING) without the submodule."""
    global _configured
    if not available():
        raise RuntimeError(MISSING)
    if str(PACKAGE) not in sys.path:
        sys.path.insert(0, str(PACKAGE))
    import biofamily_ai
    from biofamily_ai import host
    if not _configured:
        # a whole analysis is one CLI turn (mcp_bridge.py), so the turn may take as long as the run
        host.configure(name="BioAnalyst", server="benchanalyst", token_env="BENCHANALYST_MCP_TOKEN",
                       settings="Settings → Model", allow_loopback=lambda: True,
                       turn_timeout_s=7 * 24 * 3600, tool_timeout_s=TOOL_TIMEOUT_S)
        _configured = True
    return biofamily_ai


def ui_dir():
    """The shared browser files, or None without the submodule."""
    return PACKAGE / "biofamily_ai" / "ui" if available() else None
