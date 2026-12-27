"""`bioanalyst analyze` with the Claude provider's native-call salvage on in every mode (exploratory "patched" arm of
eval/RECENT-PAPERS-EVAL.md). Product code is not changed: this wrapper patches it at run time.

Why: with web search off (the default), `CLIChatClient._run_cli` reads `claude -p --output-format json`, which keeps only
the final result. When the model calls one of BioAnalyst's tools natively (instead of in the JSON envelope), the CLI
refuses it ("No such tool available") and the call is lost; the salvage in `CLIChatClient.create` only works on the
stream-json path used when web search is on (benchanalyst/providers.py, claude_command and _run_cli). In the shipped
runs this ended 5 of 31 agent runs early (IF, IHC, western blot, qPCR s5d twice) and slowed others.

The patch: always ask for stream-json (with no tools when the web is off) and parse it with `_stream_result`, so
native calls are salvaged as on the web path.

    .venv/bin/python eval/recent_papers/agent_patched.py analyze DATA --out OUT --provider claude --model M [--home H]
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchanalyst import cli, providers  # noqa: E402

_orig_cmd = providers.CLIChatClient.claude_command


def claude_command(self):
    cmd = _orig_cmd(self)
    if self.web:
        return cmd
    i = cmd.index("--output-format")
    cmd[i + 1] = "stream-json"
    cmd.insert(i + 2, "--verbose")
    return cmd


def _run_cli(self, prompt):
    if self.provider != "claude":
        return _orig_run(self, prompt)
    p = subprocess.run(self.claude_command(), input=prompt, capture_output=True, text=True,
                       timeout=self.timeout_s, cwd=tempfile.gettempdir())
    if p.returncode != 0 and not p.stdout.strip():
        raise RuntimeError(f"claude -p failed ({p.returncode}): {p.stderr.strip()[:300]}")
    try:
        out = providers._stream_result(p.stdout, self.last_web, self.last_native)
    except json.JSONDecodeError:
        if providers._cli_error(None, p.stdout):
            raise providers.CLIUsageLimit(f"claude -p: {providers._cli_error(None, p.stdout)}") from None
        return p.stdout
    if not isinstance(out.get("structured_output"), dict) and providers._cli_error(out, None):
        raise providers.CLIUsageLimit(f"claude -p: {providers._cli_error(out, None)}")
    if isinstance(out.get("structured_output"), dict):
        return json.dumps(out["structured_output"])
    return str(out.get("result") or "")


_orig_run = providers.CLIChatClient._run_cli
providers.CLIChatClient.claude_command = claude_command
providers.CLIChatClient._run_cli = _run_cli

if __name__ == "__main__":
    assert shutil.which("claude"), "the claude CLI is needed"
    sys.exit(cli.main(sys.argv[1:]))
