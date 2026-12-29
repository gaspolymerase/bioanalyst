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
    with tool calls in a JSON envelope, so the agent loop runs unchanged on either CLI. With web=True (claude only,
    the chat box's globe) the reply may first search the web; what it looked up is added to the reply.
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
# the chat box's model and effort pickers (Claude Code only: the CLI's --model and --effort)
CLAUDE_MODELS = (("claude-sonnet-5-5", "Sonnet 5.5", "Fast, and lighter on your plan's limits"),
                 ("claude-opus-5-5", "Opus 5.5", "The most capable; uses more of your plan"))
DEFAULT_CLAUDE_MODEL = CLAUDE_MODELS[0][0]
EFFORTS = (("low", "Low", "Quickest, fewest tokens"), ("medium", "Medium", "Balanced"),
           ("high", "High", "More thorough"), ("xhigh", "Extra high", "Hard analyses"),
           ("max", "Max", "Slowest; uses the most of your plan"))


def claude_model_of(cfg):
    """The Claude model a run or chat uses: a claude-* model named in the config (the CLI's --model, the evaluation),
    else the one picked in the chat box."""
    m = str(getattr(cfg, "model", "") or "")
    return m if m.startswith("claude") else (getattr(cfg, "claude_model", None) or DEFAULT_CLAUDE_MODEL)


def client_for(cfg, timeout_s=None):
    """The CLI client of the chosen provider, with the model and effort picked in the chat box (Claude Code)."""
    claude = cfg.provider == "claude"
    return CLIChatClient(cfg.provider, timeout_s=timeout_s or getattr(cfg, "request_timeout_s", 600),
                         effort=getattr(cfg, "effort", None) if claude else None,
                         model=claude_model_of(cfg) if claude else None,
                         web=bool(getattr(cfg, "web_search", False)) if claude else False)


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
        if pid == "claude":
            out[-1].update(models=[{"id": i, "name": n, "note": t} for i, n, t in CLAUDE_MODELS],
                           model=claude_model_of(cfg),
                           efforts=[{"id": i, "name": n, "note": t} for i, n, t in EFFORTS],
                           effort=getattr(cfg, "effort", None),
                           web_search=bool(getattr(cfg, "web_search", False)))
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
CLI_SYSTEM = ("You are the model behind BioAnalyst's analysis agent. Each request holds the agent's tools and the "
              "conversation so far. You call tools by listing them in the tool_calls array of your JSON reply: BioAnalyst "
              "runs each one and sends you its result in the next request. That is the only way to run them here (there "
              "is no native tool calling and no tool syntax in text). Every listed tool exists: if you call one natively "
              "by mistake, the CLI answers \"No such tool available\", which does not mean the tool is missing; "
              "BioAnalyst still runs that call and sends its result next, so do not work around it. Reply with the JSON "
              "object only.")
# added when the scientist lets the model search the web (the chat box's globe; off in batch runs and the evaluation)
CLI_WEB = (" The one exception: you can search the web yourself with your own WebSearch and WebFetch tools before you "
           "reply, to look up published knowledge (marker genes, cell type names, methods, kits and instruments). Those "
           "two are your only native tools. Every tool listed in the request is BioAnalyst's: never call one natively, "
           "list it in tool_calls. Say in content what you looked up and where. Results, numbers and figures come only "
           "from BioAnalyst's tools and the scientist's data, never from a web page.")
# the reply's shape, enforced by the CLI (--json-schema): content and tool_calls, each call a name and its arguments
CLI_SCHEMA = json.dumps({"type": "object", "properties": {
    "content": {"type": "string"},
    "tool_calls": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "arguments": {"type": "object"}}, "required": ["name", "arguments"]}}},
    "required": ["content", "tool_calls"]})
ENVELOPE = """You are the model behind a tool-using agent. Reply with ONE JSON object and nothing else:
{"content": "<short text for the scientist, may be empty>", "tool_calls": [{"name": "<tool>", "arguments": {...}}]}
Use only the tools listed. Call at least one tool unless you have nothing left to do.

TOOLS:
{tools}

CONVERSATION (system, user, assistant and tool messages in order):
{messages}
"""


# put before a tool result whose call the model made natively: the CLI refused it ("No such tool available"), BioAnalyst
# ran it, and the model must not read the refusal as the tool being unavailable
SALVAGE_NOTE = ("(BioAnalyst note: {name} is a BioAnalyst tool and it exists. Your call to it was made natively, which "
                "the CLI refuses with \"No such tool available\"; BioAnalyst executed the call anyway and its result "
                "follows. Next time list it in tool_calls.)")
# a sentence of the model's reply that reads the CLI's refusal as the tool being unavailable
_REFUSAL_RE = re.compile(r"no such tool|tools? (?:is|are|was|were) (?:not|un)available", re.I)
_UNAVAILABLE_RE = re.compile(r"not available|unavailable|not applied|wasn't applied|refused|rejected|failed|"
                             r"not exist|doesn't exist|does not exist|not found", re.I)


def _drop_refusal_text(text, names):
    """text without the sentences that say a tool the model called natively was unavailable or refused."""
    if not text:
        return text
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    keep = [x for x in parts if not (_REFUSAL_RE.search(x)
                                     or (_UNAVAILABLE_RE.search(x) and any(n in x for n in names)))]
    return " ".join(x.strip() for x in keep if x.strip())


def _prompt(messages, tools, salvaged=None):
    # every tool in full: its whole description and parameter schema (the required ones named). Cutting them short
    # (400 and 600 characters, before 2026-12-11) hid options and rules from the model, which then failed in ways that
    # looked like the tools' fault.
    def one(t):
        f = t["function"]
        ps = f.get("parameters") or {}
        return (f"- {f['name']}: {f.get('description', '')}\n  parameters: {json.dumps(ps.get('properties', {}))}"
                + (f"\n  required: {json.dumps(ps.get('required'))}" if ps.get("required") else ""))
    tl = "\n".join(one(t) for t in tools or [])
    ms = []
    for m in messages:
        c = m.get("content") or ""
        if m.get("tool_calls"):
            c += "\nTOOL CALLS: " + json.dumps([{"name": x["function"]["name"], "arguments": x["function"]["arguments"]}
                                                for x in m["tool_calls"]])
        if m.get("role") == "tool" and (salvaged or {}).get(m.get("tool_call_id")):
            c = SALVAGE_NOTE.replace("{name}", salvaged[m["tool_call_id"]]) + "\n" + c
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


class CLIUsageLimit(RuntimeError):
    """The CLI's plan limit was reached: the run stops here (infrastructure), never treated as the model's reply."""


_LIMIT_RE = re.compile(r"\bhit your .{0,40}limit\b|usage limit|rate limit", re.I)


def _cli_error(out, text):
    """The CLI's own failure in its JSON output (is_error, or a plan-limit message given as the result), or None."""
    msg = str((out or {}).get("result") or text or "")
    if (out or {}).get("is_error") or (_LIMIT_RE.search(msg) and len(msg) < 300):
        return msg.strip()[:300] or "is_error"
    return None


def _stream_result(stdout, record, native=None):
    """The result event of `claude -p --output-format stream-json`; each web search (its query and the links it
    found) and each page opened is appended to record. A call the model made natively to one of BioAnalyst's tools
    (the CLI refuses it: "No such tool available") is appended to native as {"name", "arguments"}, so it still runs.
    A JSONDecodeError when there is no result event."""
    out, by_id = None, {}
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = e.get("type")
        if t == "result":
            out = e
        elif t in ("assistant", "user"):
            content = (e.get("message") or {}).get("content")
            for c in content if isinstance(content, list) else []:
                if c.get("type") == "tool_use" and c.get("name") in ("WebSearch", "WebFetch"):
                    inp = c.get("input") or {}
                    ent = ({"query": str(inp.get("query", "")), "links": []} if c["name"] == "WebSearch"
                           else {"url": str(inp.get("url", ""))})
                    by_id[c.get("id")] = ent
                    record.append(ent)
                elif c.get("type") == "tool_use" and c.get("name") != "StructuredOutput" and native is not None:
                    args = c.get("input") or {}
                    if set(args) == {"arguments"}:       # the envelope's shape, given as the native call's input
                        args = args["arguments"]
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except json.JSONDecodeError:
                                args = {}
                    args = args if isinstance(args, dict) else {}
                    for k, v in list(args.items()):     # an object or list given as JSON text: the object itself
                        if isinstance(v, str) and v.strip()[:1] in ("{", "["):
                            try:
                                args[k] = json.loads(v)
                            except json.JSONDecodeError:
                                pass
                    native.append({"name": str(c.get("name")), "arguments": args})
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in by_id:
                    ent = by_id[c["tool_use_id"]]
                    if "links" in ent:
                        body = c.get("content")
                        body = body if isinstance(body, str) else json.dumps(body)
                        ent["links"] = [u for u in re.findall(r'"url"\s*:\s*"([^"]+)"', body)][:5]
    if out is None:
        raise json.JSONDecodeError("no result event", stdout[:80], 0)
    return out


def web_note(record):
    """One short paragraph of what a reply looked up online: each search's words and its first links, each page."""
    parts = []
    for e in record:
        if "query" in e:
            parts.append(f'searched "{e["query"]}"' + (f' ({", ".join(e["links"][:3])})' if e["links"] else ""))
        elif e.get("url"):
            parts.append(f"opened {e['url']}")
    return "Looked up online: " + "; ".join(parts) + "." if parts else ""


class CLIChatClient:
    """chat.completions.create(model, messages, tools, ...) answered by the claude or codex CLI."""

    def __init__(self, provider, timeout_s=600, runner=None, effort=None, model=None, web=False):
        if provider not in ("claude", "codex"):
            raise ValueError(provider)
        self.provider, self.timeout_s = provider, timeout_s
        self.effort = effort or os.environ.get("BENCHANALYST_EFFORT") or None
        self.fixed_model = model             # the model picked in the chat box: wins over the request's model name
        self.model = model
        self.structured = True               # the reply's shape enforced by the CLI (claude only)
        self.web = bool(web) and provider == "claude"   # the CLI's WebSearch and WebFetch, nothing else
        self.last_web = []                   # what the last reply looked up: [{"query", "links"}] and [{"url"}]
        self.last_native = []                # BioAnalyst calls the last reply made natively (refused by the CLI)
        self.salvaged = {}                   # call id -> tool name of every such call that was run (noted in prompts)
        self.runner = runner or self._run_cli
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id=provider)]))

    def claude_command(self):
        """`claude -p` as a plain model call: its own agent prompt replaced by the envelope's rule, no built-in tools
        (it must not run commands on this computer) except, when the scientist allows it, WebSearch and WebFetch; no
        MCP servers, no settings (so no hooks), no saved session; the model named in the agent's config
        (claude-opus-5-5, claude-sonnet-5-5, ...) and an effort when given."""
        # stream-json in every mode: it reports each web search and page (for the record) and each BioAnalyst tool the
        # model called natively, which the CLI refuses ("No such tool available") and create() then still runs. With
        # `--output-format json` (web off, before 2026-12-28) only the final result came back and such calls were lost.
        if self.web:     # web lookups only
            cmd = [shutil.which("claude") or "claude", "-p", "--output-format", "stream-json", "--verbose",
                   "--setting-sources", "", "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch WebFetch",
                   "--strict-mcp-config", "--no-session-persistence", "--system-prompt", CLI_SYSTEM + CLI_WEB]
        else:
            cmd = [shutil.which("claude") or "claude", "-p", "--output-format", "stream-json", "--verbose",
                   "--setting-sources", "", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                   "--system-prompt", CLI_SYSTEM]
        if self.model and str(self.model).startswith("claude"):
            cmd += ["--model", str(self.model)]
        if self.effort:
            cmd += ["--effort", str(self.effort)]
        if self.structured:
            cmd += ["--json-schema", CLI_SCHEMA]
        return cmd

    def _run_cli(self, prompt):
        if self.provider == "claude":
            p = subprocess.run(self.claude_command(), input=prompt, capture_output=True, text=True,
                               timeout=self.timeout_s, cwd=tempfile.gettempdir())
            if p.returncode != 0 and not p.stdout.strip():
                raise RuntimeError(f"claude -p failed ({p.returncode}): {p.stderr.strip()[:300]}")
            try:
                out = _stream_result(p.stdout, self.last_web, self.last_native)
            except json.JSONDecodeError:
                if _cli_error(None, p.stdout):
                    raise CLIUsageLimit(f"claude -p: {_cli_error(None, p.stdout)}") from None
                return p.stdout
            if not isinstance(out.get("structured_output"), dict) and _cli_error(out, None):
                raise CLIUsageLimit(f"claude -p: {_cli_error(out, None)}")
            if isinstance(out.get("structured_output"), dict):      # --json-schema: the envelope itself
                return json.dumps(out["structured_output"])
            return str(out.get("result") or "")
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
        if model and not self.fixed_model:
            self.model = model
        self.last_web, self.last_native = [], []
        text = self.runner(_prompt(messages, tools, self.salvaged))
        env = parse_envelope(text) if tools else {"content": text, "tool_calls": []}
        names = {(t.get("function") or {}).get("name") for t in tools or ()}
        salvaged, seen = [], set()
        for c in self.last_native:
            key = (c["name"], json.dumps(c.get("arguments") or {}, sort_keys=True, default=str))
            if c["name"] in names and key not in seen:
                seen.add(key)
                salvaged.append(c)
        if salvaged:
            # the model sometimes calls a listed tool natively (web on or off); the CLI refuses it and the reply then
            # says the step "was not applied" or the tool "is not available". The call is what the model meant, so it
            # runs (first: it was made first), unless the reply's tool_calls already call that tool again; the reply's
            # words about the refusal would be wrong, so they go, and the call's result is marked in later prompts as
            # a BioAnalyst tool's result (SALVAGE_NOTE)
            again = {c["name"] for c in env["tool_calls"]}
            extra = [c for c in salvaged if c["name"] not in again]
            native_names = {c["name"] for c in salvaged}
            env = {"content": _drop_refusal_text(env["content"], native_names) if env["tool_calls"] else "",
                   "tool_calls": extra + env["tool_calls"]}
        else:
            extra = []
        if self.last_web:    # the record of what was looked up goes with the reply, in the chat and the run's log
            env["content"] = ((env["content"] or "").rstrip() + "\n\n" + web_note(self.last_web)).strip()
        calls = [SimpleNamespace(id=f"cli{time.monotonic_ns()}_{i}", type="function",
                                 function=SimpleNamespace(name=c["name"], arguments=json.dumps(c.get("arguments") or {})))
                 for i, c in enumerate(env["tool_calls"])]
        for c, x in zip(env["tool_calls"], calls):
            if any(c is e for e in extra):
                self.salvaged[x.id] = c["name"]
        msg = SimpleNamespace(content=env["content"], tool_calls=calls or None, reasoning_content=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], usage=None)
