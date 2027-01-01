"""A local MCP server for one Claude Code or Codex turn: how the CLI reaches BioAnalyst's tools (providers.py).

The CLI runs headless with no tools of its own (biofamily_ai.cli) and this server as its only MCP server, at
http://127.0.0.1:<port>/mcp with a token made for the turn. tools/list gives the agent's tools as the loop gave
them; tools/call does not run the tool: it hands the call to the agent loop (Bridge.calls) and answers when the loop
has run it (Pending.answer). So the agent loop stays what it is with the local model (the turn budget, the
scientist's messages, checkpoints, the trajectory log), and only the model behind it differs.

MCP's streamable HTTP, kept to what the CLIs need (as BioManager's /api/v1/mcp): one JSON-RPC message (or a batch)
per POST, answered with JSON; no event stream (GET is 405) and no session. Standard library only; it listens on
the loopback only and refuses a request without the token.
"""
import hmac
import json
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = ("These are BioAnalyst's analysis tools: every number you report comes from one of them. "
                "Call them as the system prompt says; each answers when BioAnalyst has run it.")


class Pending:
    """One tools/call, waiting for the agent loop to run it."""

    def __init__(self, call_id, name, arguments):
        self.id, self.name, self.arguments = call_id, name, arguments
        self._done = threading.Event()
        self.text, self.is_error = "", False

    def answer(self, text, is_error=False):
        self.text, self.is_error = str(text), bool(is_error)
        self._done.set()

    def wait(self):
        self._done.wait()
        return self.text, self.is_error


def schema_of(tool):
    """An OpenAI-shaped tool as MCP lists it."""
    f = tool.get("function") or tool
    params = dict(f.get("parameters") or {})
    params.setdefault("type", "object")
    params.setdefault("properties", {})
    return {"name": f["name"], "description": f.get("description", ""), "inputSchema": params}


class Bridge:
    """The server for one CLI turn. calls: a queue the turn's tool calls arrive on, as ("call", Pending); the caller
    may put its own events on the same queue. close() answers any call still waiting and stops the server."""

    def __init__(self, tools, calls=None):
        self.tools = [schema_of(t) for t in tools or []]
        self.names = {t["name"] for t in self.tools}
        self.calls = calls if calls is not None else queue.Queue()
        self.token = secrets.token_urlsafe(24)
        self.waiting = {}
        self._seq = 0
        self._lock = threading.Lock()
        self._closed = False
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):          # the CLI's requests are not the app's log
                pass

            def _send(self, code, body=None, headers=()):
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                if body is not None:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _allowed(self):
                got = self.headers.get("Authorization", "")
                return self.path.split("?")[0] == "/mcp" and hmac.compare_digest(got, f"Bearer {bridge.token}")

            def do_GET(self):
                self._send(405 if self._allowed() else 401, {"error": "POST only"}, [("Allow", "POST")])

            def do_DELETE(self):
                self._send(200 if self._allowed() else 401, {})

            def do_POST(self):
                if not self._allowed():
                    self._send(401, {"error": "unauthorized"})
                    return
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
                except ValueError:
                    self._send(400, _error(None, -32700, "Parse error"))
                    return
                if isinstance(body, list):
                    answers = [a for a in (bridge.handle(m) for m in body) if a is not None]
                    self._send(200, answers) if answers else self._send(202)
                    return
                answer = bridge.handle(body)
                self._send(202) if answer is None else self._send(200, answer)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/mcp"
        threading.Thread(target=self.server.serve_forever, daemon=True, name="mcp-bridge").start()

    def handle(self, message):
        """One JSON-RPC message: its answer, or None for a notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid request")
        method, params = message["method"], message.get("params") or {}
        if "id" not in message:
            return None
        mid = message["id"]
        if method == "initialize":
            asked = str(params.get("protocolVersion") or "")
            return _result(mid, {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                                 "capabilities": {"tools": {"listChanged": False}},
                                 "serverInfo": {"name": "BioAnalyst", "title": "BioAnalyst", "version": "1"},
                                 "instructions": INSTRUCTIONS})
        if method == "ping":
            return _result(mid, {})
        if method == "tools/list":
            return _result(mid, {"tools": self.tools})
        if method == "tools/call":
            name = params.get("name")
            if name not in self.names:
                return _error(mid, -32602, f"There is no tool called {name!r}.")
            args = params.get("arguments")
            with self._lock:
                if self._closed:
                    return _result(mid, _content("BioAnalyst stopped this analysis.", True))
                self._seq += 1
                p = Pending(f"mcp{self._seq}", name, args if isinstance(args, dict) else {})
                self.waiting[p.id] = p
            self.calls.put(("call", p))
            text, is_error = p.wait()
            with self._lock:
                self.waiting.pop(p.id, None)
            return _result(mid, _content(text, is_error))
        if method in ("resources/list", "resources/templates/list", "prompts/list"):
            key = {"resources/list": "resources", "resources/templates/list": "resourceTemplates",
                   "prompts/list": "prompts"}[method]
            return _result(mid, {key: []})
        return _error(mid, -32601, f"Method not found: {method}")

    def close(self, why="BioAnalyst stopped this analysis."):
        with self._lock:
            self._closed = True
            waiting = list(self.waiting.values())
        for p in waiting:
            p.answer(why, True)
        threading.Thread(target=self.server.shutdown, daemon=True).start()
        self.server.server_close()


def _content(text, is_error):
    return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}
