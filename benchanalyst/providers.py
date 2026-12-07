"""Who runs the analyses: the local model (default), Claude Code or Codex (REDESIGN §4.2).

- local:  the OpenAI-compatible endpoint from Settings (SGLang, vLLM, Ollama), checked by agent.check_local (this
          machine or the lab network only, port 30000 refused). Lab data stays on this computer or the lab network.
- claude: the `claude` CLI (Claude Code) on this computer, run headless (`claude -p`). Signed in when
          `claude auth status --json` says loggedIn. Lab data leaves this computer (Anthropic).
- codex:  the `codex` CLI on this computer, run headless (`codex exec`). Signed in when `codex login status`
          exits 0. Lab data leaves this computer (OpenAI).

The app never stores API keys: both CLIs keep their own sign-in, and "Sign in" starts the CLI's own login flow.
Status is one of "ready", "signed_out" (installed, not signed in) or "unreachable" (not installed / no answer).

    detect(cfg, check_endpoint=None) -> [{id, name, status, detail, leaves_computer, note}]
    CLIChatClient(provider): an OpenAI-client stand-in (chat.completions.create) that asks the CLI for one reply
    with tool calls in a JSON envelope, so the agent loop runs unchanged on either CLI.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from types import SimpleNamespace

PROVIDERS = ("local", "claude", "codex")
NAMES = {"local": "Local model", "claude": "Claude Code", "codex": "Codex"}
LEAVES = {"local": False, "claude": True, "codex": True}
NOTE = {"local": "Lab data stays on this computer or the lab network.",
        "claude": "Lab data leaves this computer: it is sent to Anthropic through Claude Code.",
        "codex": "Lab data leaves this computer: it is sent to OpenAI through Codex."}
STATUS_WORDS = {"ready": "Ready", "signed_out": "Not signed in", "unreachable": "Unreachable"}
TIMEOUT_S = 15


def _run(cmd, timeout=TIMEOUT_S):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)


def claude_status():
    exe = shutil.which("claude")
    if not exe:
        return "unreachable", "The claude command is not installed on this computer."
    rc, out, err = _run([exe, "auth", "status", "--json"])
    if rc is None:
        return "unreachable", f"claude did not answer: {err.strip()[:160]}"
    try:
        d = json.loads(out)
    except json.JSONDecodeError:
        d = {}
    if d.get("loggedIn"):
        return "ready", "Signed in" + (f" ({d['authMethod']})" if d.get("authMethod") else "")
    return "signed_out", "Not signed in"


def codex_status():
    exe = shutil.which("codex")
    if not exe:
        return "unreachable", "The codex command is not installed on this computer."
    rc, out, err = _run([exe, "login", "status"])
    if rc is None:
        return "unreachable", f"codex did not answer: {err.strip()[:160]}"
    text = (out + err).strip()
    if rc == 0 and "not logged in" not in text.lower():
        return "ready", "Signed in"
    return "signed_out", "Not signed in"


def detect(cfg, check_endpoint=None):
    """The three providers with their status. check_endpoint(base_url, model) -> {"ok", "refused", "error"} for the
    local model (None: report the endpoint without calling it)."""
    from . import agent as agent_mod
    out = []
    url, model = cfg.base_url, cfg.model
    port = re.search(r":(\d+)", url.split("//", 1)[-1])
    try:
        agent_mod.check_local(url)
        if check_endpoint is None:
            st, detail = "ready", f"{model} · :{port.group(1) if port else ''}"
        else:
            r = check_endpoint(url, model) or {}
            st = "ready" if r.get("ok") else "unreachable"
            detail = f"{model} · :{port.group(1) if port else ''}" + ("" if r.get("ok") else f" · {r.get('error') or 'no answer'}"[:120])
    except agent_mod.RemoteEndpointRefused as e:
        st, detail = "unreachable", f"Refused: {e}"
    out.append({"id": "local", "name": NAMES["local"], "status": st, "detail": detail, "model": model,
                "port": int(port.group(1)) if port else None, "base_url": url})
    for pid, fn in (("claude", claude_status), ("codex", codex_status)):
        st, detail = fn()
        out.append({"id": pid, "name": NAMES[pid], "status": st, "detail": detail})
    for p in out:
        p.update(status_word=STATUS_WORDS[p["status"]], leaves_computer=LEAVES[p["id"]], note=NOTE[p["id"]],
                 can_sign_in=p["id"] != "local" and p["status"] == "signed_out")
    return out


def sign_in(provider):
    """Start the CLI's own login flow (it opens the browser). Returns the started process (not waited for)."""
    cmd = {"claude": ["claude", "auth", "login"], "codex": ["codex", "login"]}.get(provider)
    if not cmd:
        raise ValueError(f"{provider} has no sign-in")
    exe = shutil.which(cmd[0])
    if not exe:
        raise FileNotFoundError(f"the {cmd[0]} command is not installed on this computer")
    return subprocess.Popen([exe, *cmd[1:]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


# ------------------------------------------------------------------ the agent loop on a CLI
ENVELOPE = """You are the model behind a tool-using agent. Reply with ONE JSON object and nothing else:
{"content": "<short text for the scientist, may be empty>", "tool_calls": [{"name": "<tool>", "arguments": {...}}]}
Use only the tools listed. Call at least one tool unless you have nothing left to do.

TOOLS:
{tools}

CONVERSATION (system, user, assistant and tool messages in order):
{messages}
"""


def _prompt(messages, tools):
    tl = "\n".join(f"- {t['function']['name']}: {t['function'].get('description', '')[:400]} "
                   f"params={json.dumps(t['function'].get('parameters', {}).get('properties', {}))[:600]}"
                   for t in tools or [])
    ms = []
    for m in messages:
        c = m.get("content") or ""
        if m.get("tool_calls"):
            c += "\nTOOL CALLS: " + json.dumps([{"name": x["function"]["name"], "arguments": x["function"]["arguments"]}
                                                for x in m["tool_calls"]])
        ms.append(f"[{m['role']}] {c}")
    return ENVELOPE.replace("{tools}", tl or "(none: answer in content)").replace("{messages}", "\n\n".join(ms))


def parse_envelope(text):
    """The JSON object in a CLI reply (it may be fenced or have words around it)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {"content": (text or "").strip(), "tool_calls": []}
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"content": (text or "").strip(), "tool_calls": []}
    return {"content": str(d.get("content") or ""), "tool_calls": [c for c in d.get("tool_calls") or []
                                                                     if isinstance(c, dict) and c.get("name")]}


class CLIChatClient:
    """chat.completions.create(model, messages, tools, ...) answered by the claude or codex CLI."""

    def __init__(self, provider, timeout_s=600, runner=None):
        if provider not in ("claude", "codex"):
            raise ValueError(provider)
        self.provider, self.timeout_s = provider, timeout_s
        self.runner = runner or self._run_cli
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id=provider)]))

    def _run_cli(self, prompt):
        if self.provider == "claude":
            p = subprocess.run([shutil.which("claude") or "claude", "-p", "--output-format", "json"], input=prompt,
                               capture_output=True, text=True, timeout=self.timeout_s)
            try:
                return json.loads(p.stdout).get("result") or ""
            except json.JSONDecodeError:
                return p.stdout
        fd, last = tempfile.mkstemp(suffix=".txt")
        os.close(fd)
        try:
            subprocess.run([shutil.which("codex") or "codex", "exec", "--skip-git-repo-check",
                            "--output-last-message", last, "-"], input=prompt, capture_output=True, text=True,
                           timeout=self.timeout_s)
            with open(last) as f:
                return f.read()
        finally:
            os.unlink(last)

    def create(self, model=None, messages=(), tools=None, **kw):
        text = self.runner(_prompt(messages, tools))
        env = parse_envelope(text) if tools else {"content": text, "tool_calls": []}
        calls = [SimpleNamespace(id=f"cli{time.monotonic_ns()}_{i}", type="function",
                                 function=SimpleNamespace(name=c["name"], arguments=json.dumps(c.get("arguments") or {})))
                 for i, c in enumerate(env["tool_calls"])]
        msg = SimpleNamespace(content=env["content"], tool_calls=calls or None, reasoning_content=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], usage=None)
