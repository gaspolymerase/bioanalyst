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
    CLIChatClient(provider): an OpenAI-client stand-in (chat.completions.create), so the agent loop runs unchanged on
    either CLI. The CLI is BioManager's shared driver (biofamily_ai.cli, shared_ai.py): headless, no tools of its own,
    BioAnalyst's tools over a local MCP server (mcp_bridge.py) that hands each call back to the agent loop. With
    web=True (claude only, the chat box's globe) it may also search the web; what it looked up is added to the reply.
"""

import json
import queue
import re
import shutil
import subprocess
import threading
import weakref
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
    from . import shared_ai
    for pid, fn in (("claude", claude_status), ("codex", codex_status)):
        st, detail = fn() if shared_ai.available() else ("unreachable", shared_ai.MISSING)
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
CLI_NAMES = {"claude": "claude_code", "codex": "codex"}      # biofamily_ai.cli's names
CLI_SYSTEM = ("You are the model behind BioAnalyst's analysis agent. Your tools are BioAnalyst's, on its MCP server "
              "(benchanalyst): call them directly, as many as a step needs. BioAnalyst runs each call on the "
              "scientist's data and gives you its result, with any message from the scientist or BioAnalyst added "
              "after it. You have no other tools: no shell and no files of your own. When you have nothing left to "
              "call, say so in a short text reply.\n\n")
# added when the scientist lets the model search the web (the chat box's globe; off in batch runs and the evaluation)
CLI_WEB = ("You may also search the web with your own WebSearch and WebFetch, to look up published knowledge (marker "
           "genes, cell type names, methods, kits and instruments). Say what you looked up and where. Results, numbers "
           "and figures come only from BioAnalyst's tools and the scientist's data, never from a web page.\n\n")
TOOL_RESULT_MAX = 6000       # characters of one earlier tool result in the transcript a new CLI turn starts from
GATHER_S = 0.5               # calls the CLI makes together (in parallel) are handed to the loop together


class CLIUsageLimit(RuntimeError):
    """The CLI's plan limit was reached: the run stops here (infrastructure), never treated as the model's reply."""


_LIMIT_RE = re.compile(r"\bhit your .{0,40}limit\b|usage limit|rate limit", re.I)


def _limit(message):
    """The CLI's words when they say its plan's limit was reached, else None."""
    msg = str(message or "")
    return msg.strip()[:300] if _LIMIT_RE.search(msg) else None


def web_note(record):
    """One short paragraph of what a reply looked up online: each search's words and its first links, each page."""
    parts = []
    for e in record:
        if "query" in e:
            parts.append(f'searched "{e["query"]}"' + (f' ({", ".join(e["links"][:3])})' if e["links"] else ""))
        elif e.get("url"):
            parts.append(f"opened {e['url']}")
    return "Looked up online: " + "; ".join(parts) + "." if parts else ""


def _text(content):
    if isinstance(content, list):
        return "".join(c.get("text", "") for c in content if isinstance(c, dict))
    return str(content or "")


def transcript(messages):
    """The conversation for a CLI turn that starts afresh: the system prompt apart, and the rest as text, tool results
    included (each up to TOOL_RESULT_MAX), ending with the latest words for the model."""
    system = "\n\n".join(_text(m.get("content")) for m in messages if m.get("role") == "system")
    rest = [m for m in messages if m.get("role") != "system"]
    if len(rest) == 1 and rest[0].get("role") == "user":
        return system, _text(rest[0].get("content"))
    names, lines = {}, []
    for m in rest:
        role, text = m.get("role"), _text(m.get("content"))
        if role == "assistant":
            calls = m.get("tool_calls") or []
            for c in calls:
                names[c.get("id")] = c["function"]["name"]
            said = [f"You: {text}"] if text.strip() else []
            said += [f"(You called {c['function']['name']} {c['function'].get('arguments') or '{}'})" for c in calls]
            lines += said
        elif role == "tool":
            body = text if len(text) <= TOOL_RESULT_MAX else text[:TOOL_RESULT_MAX] + " … (cut here)"
            lines.append(f"[{names.get(m.get('tool_call_id'), 'tool')} answered] {body}")
        else:
            lines.append(f"BioAnalyst: {text}")
    return system, ("The analysis so far (BioAnalyst's messages, your replies and calls, and what the tools answered):"
                    "\n\n" + "\n\n".join(lines) + "\n\nGo on from here.")


class _Turn:
    """One CLI turn: the CLI's process (biofamily_ai.cli.CliProvider) and its MCP server (mcp_bridge.Bridge). Its
    events and tool calls arrive on one queue; a batch of calls goes to the agent loop, the CLI waiting meanwhile."""

    def __init__(self, client, messages, tools):
        from . import mcp_bridge, shared_ai
        shared_ai.load()
        from biofamily_ai import cli
        self.events = queue.Queue()
        self.bridge = mcp_bridge.Bridge(tools, self.events)
        self.waiting = {}                  # call id -> mcp_bridge.Pending, handed to the loop
        self.stopped = False
        system, words = transcript(messages)
        system = CLI_SYSTEM + (CLI_WEB if client.web else "") + system
        self.provider = cli.CliProvider(CLI_NAMES[client.provider], model=client.cli_model() or "",
                                        mcp_url=self.bridge.url, token=self.bridge.token,
                                        stopping=lambda: self.stopped, effort=client.effort or "", web=client.web)
        threading.Thread(target=self._run, args=([{"role": "system", "content": system},
                                                  {"role": "user", "content": words}],),
                         daemon=True, name=f"{client.provider}-turn").start()

    def _run(self, messages):
        try:
            for ev in self.provider.stream(messages):
                self.events.put(("event", ev))
        except Exception as e:  # noqa: BLE001 - the loop's create() raises it
            self.events.put(("error", e))
        finally:
            self.events.put(("end", None))

    def continues(self, messages):
        """These messages answer every call this turn handed to the loop."""
        answered = {m.get("tool_call_id") for m in messages if m.get("role") == "tool"}
        return bool(self.waiting) and set(self.waiting) <= answered

    def answer(self, messages):
        """The loop's results to the calls waiting, with what it added after them (a note on the turns left, the
        scientist's message) on the last one."""
        at = {m.get("tool_call_id"): i for i, m in enumerate(messages) if m.get("role") == "tool"}
        last = max(at[i] for i in self.waiting)
        after = [_text(m.get("content")) for m in messages[last + 1:] if m.get("role") == "user"]
        order = sorted(self.waiting, key=lambda i: at[i])
        for cid in order:
            text = _text(messages[at[cid]].get("content"))
            if cid == order[-1] and after:
                text += "\n\n[BioAnalyst] " + "\n\n[BioAnalyst] ".join(a for a in after if a.strip())
            self.waiting.pop(cid).answer(text)

    def end(self):
        self.stopped = True
        self.bridge.close()


def _end_all(turns):
    for turn in list(turns):
        turn.end()
    turns.clear()


class CLIChatClient:
    """chat.completions.create(model, messages, tools, ...) answered by Claude Code or Codex.

    A create() with tools starts a CLI turn; when the CLI calls BioAnalyst's tools the turn pauses there and create()
    returns those calls, as a model's reply would. The next create(), with the loop's tool results, resumes the same
    turn (the CLI keeps its own context). A create() that answers no waiting call (the critic, a new conversation)
    starts a turn of its own. end() stops every turn still waiting (Agent.run calls it when the run ends)."""

    def __init__(self, provider, timeout_s=600, effort=None, model=None, web=False):
        if provider not in CLI_NAMES:
            raise ValueError(provider)
        self.provider, self.timeout_s = provider, timeout_s
        self.effort = effort or None
        self.fixed_model = model             # the model picked in the chat box: wins over the request's model name
        self.model = model
        self.web = bool(web) and provider == "claude"   # the CLI's WebSearch and WebFetch, nothing else
        self.last_web = []                   # what the last reply looked up: [{"query", "links"}] and [{"url"}]
        self.turns = []
        # a client dropped by its caller (one chat message, one request) stops the turns it left waiting
        weakref.finalize(self, _end_all, self.turns)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id=provider)]))

    def cli_model(self):
        """The model named to the CLI: a claude-* model for Claude Code; Codex uses the one chosen in Codex."""
        m = str(self.model or "")
        return m if self.provider == "claude" and m.startswith("claude") else None

    def create(self, model=None, messages=(), tools=None, **kw):
        if model and not self.fixed_model:
            self.model = model
        self.last_web = []
        messages = list(messages)
        turn = next((t for t in self.turns if t.continues(messages)), None)
        if turn is not None:
            turn.answer(messages)
        else:
            turn = _Turn(self, messages, tools or [])
            self.turns.append(turn)
        return self._next(turn)

    def _next(self, turn):
        """Read the turn until the CLI calls tools (handed back as tool_calls) or it ends (its text)."""
        text, calls, web_by_id = [], [], {}
        tools = turn.bridge.names
        while True:
            try:
                kind, item = turn.events.get(timeout=GATHER_S if calls else self.timeout_s)
            except queue.Empty:
                if calls:
                    break
                self._drop(turn)
                raise TimeoutError(f"{NAMES[self.provider]} did not answer in {self.timeout_s} s") from None
            if kind == "call":
                turn.waiting[item.id] = item
                calls.append(item)
            elif kind == "event" and item["type"] == "text":
                text.append(item["delta"])
            elif kind == "event" and item["type"] == "tool_call" and item["name"] not in tools:
                web_by_id[item["id"]] = self._looked_up(item)        # WebSearch, WebFetch
            elif kind == "event" and item["type"] == "tool_result" and item["id"] in web_by_id:
                ent = web_by_id[item["id"]]
                if ent is not None and "links" in ent:
                    ent["links"] = re.findall(r'"url"\s*:\s*"([^"]+)"', item.get("content") or "")[:5]
            elif kind == "error":
                self._drop(turn)
                said = str(item)
                if _limit(said):
                    raise CLIUsageLimit(f"{self.provider}: {_limit(said)}") from None
                raise RuntimeError(said) from None
            elif kind == "end":
                self._drop(turn)
                break
        content = "".join(text).strip()
        if self.last_web:    # the record of what was looked up goes with the reply, in the chat and the run's log
            content = (content + "\n\n" + web_note(self.last_web)).strip()
        tool_calls = [SimpleNamespace(id=p.id, type="function",
                                      function=SimpleNamespace(name=p.name, arguments=json.dumps(p.arguments)))
                      for p in calls]
        msg = SimpleNamespace(content=content, tool_calls=tool_calls or None, reasoning_content=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="tool_calls" if calls else "stop")],
                               usage=None)

    def _looked_up(self, call):
        args = call.get("arguments") or {}
        if call["name"] == "WebSearch":
            ent = {"query": str(args.get("query", "")), "links": []}
        elif call["name"] == "WebFetch":
            ent = {"url": str(args.get("url", ""))}
        else:
            return None
        self.last_web.append(ent)
        return ent

    def _drop(self, turn):
        turn.end()
        if turn in self.turns:
            self.turns.remove(turn)

    def end(self):
        """Stop every CLI turn still waiting on a tool call (the run ended, or stopped)."""
        for turn in list(self.turns):
            self._drop(turn)
