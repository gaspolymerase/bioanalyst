#!/usr/bin/env python3
"""A stand-in for `claude -p` and `codex exec` (tests/test_providers_claude.py): it reads its MCP server from the
command line as the real CLIs do (claude: --mcp-config; codex: -c mcp_servers.<name>.url and the token's variable),
calls BioAnalyst's tools over MCP as FAKE_CLI_SCRIPT says, and prints the CLI's own stream of events. What it was
given (its arguments, its words, each tool's answer) goes to FAKE_CLI_LOG, one JSON object a line."""
import json
import os
import re
import sys
import threading
import urllib.request

argv = sys.argv[1:]
codex = bool(argv) and argv[0] == "exec"
log_path = os.environ["FAKE_CLI_LOG"]
script = json.load(open(os.environ["FAKE_CLI_SCRIPT"]))


def log(**rec):
    with open(log_path, "a") as f:
        f.write(json.dumps(rec) + "\n")


def out(ev):
    print(json.dumps(ev), flush=True)


words = sys.stdin.read()
log(argv=argv, words=words, env_token=bool(os.environ.get("BENCHANALYST_MCP_TOKEN")))
if codex:
    url = re.search(r'mcp_servers\.benchanalyst\.url="([^"]+)"', " ".join(argv)).group(1)
    token = os.environ["BENCHANALYST_MCP_TOKEN"]
else:
    cfg = json.load(open(argv[argv.index("--mcp-config") + 1]))["mcpServers"]["benchanalyst"]
    url, token = cfg["url"], cfg["headers"]["Authorization"][7:]
seq = [0]


def rpc(method, params=None):
    seq[0] += 1
    body = json.dumps({"jsonrpc": "2.0", "id": seq[0], "method": method, "params": params or {}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())


rpc("initialize", {"protocolVersion": "2025-06-18"})
tools = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
log(tools=tools)
turn = script.pop(0) if script else [{"say": "done"}]      # each run of the CLI plays the next turn
json.dump(script, open(os.environ["FAKE_CLI_SCRIPT"], "w"))
steps = turn if isinstance(turn, list) else [turn]
n = 0
for st in steps:
    if "limit" in st:
        out({"type": "result", "subtype": "error", "is_error": True, "result": st["limit"], "usage": {}})
        sys.exit(1)
    if "search" in st:
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "w1", "name": "WebSearch",
                                                           "input": {"query": st["search"]}}]}})
        out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "w1",
             "content": 'Links: [{"title":"A","url":"https://example.org/a"}]'}]}})
    if "call" in st:
        calls = st["call"]
        results = [None] * len(calls)
        ids = []
        for c in calls:
            n += 1
            ids.append(f"t{n}")
        if codex:
            for i, c in zip(ids, calls):
                out({"type": "item.started", "item": {"id": i, "type": "mcp_tool_call", "tool": c["name"],
                                                      "arguments": c["arguments"]}})
        else:
            out({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": i, "name": f"mcp__benchanalyst__{c['name']}", "input": c["arguments"]}
                for i, c in zip(ids, calls)]}})

        def one(k, c):
            results[k] = rpc("tools/call", {"name": c["name"], "arguments": c["arguments"]})

        threads = [threading.Thread(target=one, args=(k, c)) for k, c in enumerate(calls)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for i, c, r in zip(ids, calls, results):
            res = r.get("result") or {}
            text = "".join(x.get("text", "") for x in res.get("content") or [])
            log(tool=c["name"], result=text, is_error=res.get("isError"), error=r.get("error"))
            if codex:
                out({"type": "item.completed", "item": {"id": i, "type": "mcp_tool_call", "tool": c["name"],
                     "arguments": c["arguments"], "status": "completed", "result": {"content": res.get("content")}}})
            else:
                out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i,
                                                              "content": text, "is_error": res.get("isError")}]}})
    if "say" in st:
        if codex:
            out({"type": "item.completed", "item": {"type": "agent_message", "text": st["say"]}})
        else:
            out({"type": "assistant", "message": {"content": [{"type": "text", "text": st["say"]}]}})
if codex:
    out({"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}})
else:
    out({"type": "result", "subtype": "success", "is_error": False, "usage": {"input_tokens": 1, "output_tokens": 1}})
