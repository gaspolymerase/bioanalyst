"""Claude Code and Codex as the model behind the agent (providers.CLIChatClient): BioManager's shared CLI driver
(biofamily_ai.cli, the submodule vendor/biomanager) runs the CLI with only BioAnalyst's tools, over a local MCP server
(mcp_bridge.py) that hands each call back to the agent loop. Here the CLI is tests/fakes/fake_cli.py, which speaks
MCP and the CLIs' own event streams as they do; the model, effort and web switches reach its command line."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from benchanalyst import mcp_bridge, providers as P, shared_ai

pytestmark = pytest.mark.skipif(not shared_ai.available(), reason=shared_ai.MISSING)
FAKE = Path(__file__).parent / "fakes" / "fake_cli.py"
TOOLS = [{"type": "function", "function": {"name": "qpcr_load", "description": "Load the plate.",
                                           "parameters": {"properties": {"files": {"type": "array"}}}}},
         {"type": "function", "function": {"name": "qpcr_ddct", "description": "ΔΔCt.", "parameters": {}}}]


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """The fake CLI as the installed claude/codex, playing the turns given to it; returns (play, log)."""
    shared_ai.load()
    from biofamily_ai import cli as shared_cli
    wrapper = tmp_path / "fakecli"
    wrapper.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE} \"$@\"\n")
    wrapper.chmod(0o755)
    monkeypatch.setattr(shared_cli, "find", lambda name: str(wrapper))
    monkeypatch.setattr(shared_cli, "_codex_own_model", lambda home="": "")
    log, script = tmp_path / "log.jsonl", tmp_path / "script.json"
    monkeypatch.setenv("FAKE_CLI_LOG", str(log))
    monkeypatch.setenv("FAKE_CLI_SCRIPT", str(script))

    def play(*turns):
        script.write_text(json.dumps(list(turns)))

    def seen():
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return play, seen


def sysuser(text="Analyse the plate."):
    return [{"role": "system", "content": "You are BioAnalyst's agent."}, {"role": "user", "content": text}]


def step(messages, reply, results, note=None):
    """What the agent loop does with a reply: the assistant message, each tool's result, a note of its own."""
    m = reply.choices[0].message
    messages.append({"role": "assistant", "content": m.content or "", "tool_calls": [
        {"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
        for c in m.tool_calls]})
    for c, r in zip(m.tool_calls, results):
        messages.append({"role": "tool", "tool_call_id": c.id, "content": r})
    if note:
        messages.append({"role": "user", "content": note})


def test_a_turn_calls_the_tools_over_mcp_and_the_loop_runs_each(cli):
    play, seen = cli
    play([{"call": [{"name": "qpcr_load", "arguments": {"files": ["plate.csv"]}}]},
          {"call": [{"name": "qpcr_ddct", "arguments": {}}]},
          {"say": "GAPDH-normalised fold change is 2.1."}])
    c = P.CLIChatClient("claude", model="claude-sonnet-5-5", effort="high")
    msgs = sysuser()
    r = c.create(model="qwen3", messages=msgs, tools=TOOLS)
    m = r.choices[0].message
    assert [(x.function.name, json.loads(x.function.arguments)) for x in m.tool_calls] == [
        ("qpcr_load", {"files": ["plate.csv"]})]
    step(msgs, r, ["loaded 96 wells"], note="8 turns left.")
    r = c.create(messages=msgs, tools=TOOLS)
    assert r.choices[0].message.tool_calls[0].function.name == "qpcr_ddct"
    step(msgs, r, ["ΔΔCt written to ddct.csv"])
    r = c.create(messages=msgs, tools=TOOLS)
    assert r.choices[0].message.tool_calls is None
    assert r.choices[0].message.content == "GAPDH-normalised fold change is 2.1."
    log = seen()
    run = log[0]
    assert run["words"] == "Analyse the plate." and len([x for x in log if "argv" in x]) == 1, "one CLI turn"
    args = run["argv"]
    assert args[args.index("--tools") + 1] == "" and args[args.index("--allowedTools") + 1] == "mcp__benchanalyst"
    assert args[args.index("--model") + 1] == "claude-sonnet-5-5" and args[args.index("--effort") + 1] == "high"
    assert args[args.index("--system-prompt") + 1].startswith(P.CLI_SYSTEM)
    assert "You are BioAnalyst's agent." in args[args.index("--system-prompt") + 1]
    assert log[1]["tools"] == ["qpcr_load", "qpcr_ddct"]
    answers = [x for x in log if "tool" in x]
    assert answers[0]["result"] == "loaded 96 wells\n\n[BioAnalyst] 8 turns left."      # the loop's note goes along
    assert answers[1]["result"] == "ΔΔCt written to ddct.csv" and c.turns == []


def test_calls_made_together_come_back_together_and_a_second_conversation_waits_its_turn(cli):
    """Claude calls tools in parallel: one reply with both. The critic asks its own question meanwhile: a turn of
    its own, and the analysis's turn goes on after it."""
    play, seen = cli
    play([{"call": [{"name": "qpcr_load", "arguments": {}}, {"name": "qpcr_ddct", "arguments": {}}]},
          {"say": "Both done."}],
         [{"say": "The report holds up."}])
    c = P.CLIChatClient("claude")
    msgs = sysuser()
    r = c.create(messages=msgs, tools=TOOLS)
    assert sorted(x.function.name for x in r.choices[0].message.tool_calls) == ["qpcr_ddct", "qpcr_load"]
    critic = c.create(messages=[{"role": "user", "content": "Review the report."}])
    assert critic.choices[0].message.content == "The report holds up." and len(c.turns) == 1
    step(msgs, r, ["a", "b"])
    assert c.create(messages=msgs, tools=TOOLS).choices[0].message.content == "Both done."
    assert {x["tool"]: x["result"] for x in seen() if "tool" in x} in ({"qpcr_load": "a", "qpcr_ddct": "b"},
                                                                     {"qpcr_load": "b", "qpcr_ddct": "a"})


def test_a_turn_that_ended_starts_again_from_the_whole_conversation(cli):
    """After a text reply the loop nudges; the new turn reads what happened, tool results included."""
    play, seen = cli
    play([{"call": [{"name": "qpcr_load", "arguments": {}}]}, {"say": "Loaded."}],
         [{"say": "Finishing."}])
    c = P.CLIChatClient("claude")
    msgs = sysuser()
    r = c.create(messages=msgs, tools=TOOLS)
    step(msgs, r, ["96 wells, 3 genes"])
    r = c.create(messages=msgs, tools=TOOLS)
    msgs.append({"role": "assistant", "content": r.choices[0].message.content})
    msgs.append({"role": "user", "content": "Call finish when the outputs are written."})
    assert c.create(messages=msgs, tools=TOOLS).choices[0].message.content == "Finishing."
    second = [x for x in seen() if "words" in x][1]["words"]
    assert "[qpcr_load answered] 96 wells, 3 genes" in second and "You: Loaded." in second
    assert second.index("(You called qpcr_load") < second.index("96 wells")
    assert "Call finish when the outputs are written." in second


def test_the_end_of_a_run_stops_a_turn_waiting_on_a_tool(cli):
    play, seen = cli
    play([{"call": [{"name": "qpcr_load", "arguments": {}}]}, {"say": "never"}])
    c = P.CLIChatClient("codex")
    r = c.create(messages=sysuser(), tools=TOOLS)
    assert r.choices[0].message.tool_calls[0].function.name == "qpcr_load"
    c.end()
    assert c.turns == []
    for _ in range(600):
        got = [x for x in seen() if "tool" in x]
        if got:
            break
        import time
        time.sleep(0.05)
    assert got[0]["is_error"] and "stopped" in got[0]["result"]
    run = [x for x in seen() if "argv" in x][0]
    assert run["env_token"] and 'mcp_servers.benchanalyst.tool_timeout_sec=86400' in run["argv"]
    assert run["words"].startswith(P.CLI_SYSTEM)               # Codex reads the instructions with the words


def test_a_plan_limit_stops_the_run_instead_of_reading_as_the_model(cli):
    play, _ = cli
    play([{"limit": "You've hit your 5-hour limit · resets 1pm (America/New_York)"}])
    with pytest.raises(P.CLIUsageLimit, match="5-hour limit"):
        P.CLIChatClient("claude").create(messages=sysuser(), tools=TOOLS)


def test_web_lookups_only_when_turned_on_and_what_was_looked_up_is_kept(cli):
    play, seen = cli
    play([{"search": "fetal lung tip progenitor markers"}, {"say": "Tip progenitors are SOX9+ ETV5+."}],
         [{"say": "plain"}])
    on = P.CLIChatClient("claude", web=True)
    msg = on.create(messages=sysuser("markers?"), tools=TOOLS).choices[0].message
    assert msg.content.startswith("Tip progenitors are SOX9+ ETV5+.")
    assert 'searched "fetal lung tip progenitor markers" (https://example.org/a)' in msg.content
    off = P.CLIChatClient("claude")
    off.create(messages=sysuser(), tools=TOOLS)
    runs = [x["argv"] for x in seen() if "argv" in x]
    assert runs[0][runs[0].index("--tools") + 1] == "WebSearch,WebFetch"
    assert P.CLI_WEB in runs[0][runs[0].index("--system-prompt") + 1]
    assert runs[1][runs[1].index("--tools") + 1] == "" and P.CLI_WEB not in runs[1][runs[1].index("--system-prompt") + 1]
    assert not P.CLIChatClient("codex", web=True).web           # the codex CLI is not given the web


def test_the_mcp_server_answers_only_its_own_turn():
    b = mcp_bridge.Bridge(TOOLS)
    try:
        def post(body, token=b.token):
            req = urllib.request.Request(b.url, data=json.dumps(body).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"null")
        with pytest.raises(urllib.error.HTTPError) as e:
            post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token="wrong")
        assert e.value.code == 401
        assert b.url.startswith("http://127.0.0.1:")
        _, got = post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert got["result"]["tools"][0]["inputSchema"]["type"] == "object"
        _, got = post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "rm_rf", "arguments": {}}})
        assert got["error"]["code"] == -32602
    finally:
        b.close()


def test_without_the_submodule_the_clis_say_what_is_missing(monkeypatch):
    from benchanalyst.agent import AgentConfig
    monkeypatch.setattr(shared_ai, "available", lambda: False)
    got = {p["id"]: p for p in P.detect(AgentConfig())}
    assert got["claude"]["status"] == got["codex"]["status"] == "unreachable"
    assert "git submodule update --init" in got["claude"]["detail"]


def test_chat_box_model_and_effort_reach_the_cli_and_stick(monkeypatch, tmp_path, cli):
    """The chat box's model and effort pickers: PUT /api/config, shown by /api/providers, passed to the CLI
    (--model, --effort), kept across a restart; a claude-* model named in the config (the evaluation) still wins."""
    from fastapi.testclient import TestClient
    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    play, seen = cli
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()))
    d = c.put("/api/config", json={"provider": "claude", "claude_model": "claude-opus-5-5", "effort": "high"}).json()
    assert (d["provider"], d["claude_model"], d["effort"]) == ("claude", "claude-opus-5-5", "high")
    cl = [p for p in c.get("/api/providers").json()["providers"] if p["id"] == "claude"][0]
    assert cl["model"] == "claude-opus-5-5" and cl["effort"] == "high"
    assert [m["id"] for m in cl["models"]] == ["claude-sonnet-5-5", "claude-opus-5-5"]
    assert c.put("/api/config", json={"claude_model": "gpt-9"}).status_code == 400
    assert c.put("/api/config", json={"effort": "extreme"}).status_code == 400
    assert c.put("/api/config", json={"effort": "auto"}).json()["effort"] is None
    c.put("/api/config", json={"effort": "low"})
    d2 = TestClient(create_app(home, AgentConfig())).get("/api/config").json()       # a restart keeps the picks
    assert (d2["provider"], d2["claude_model"], d2["effort"]) == ("claude", "claude-opus-5-5", "low")
    assert c.get("/api/config").json()["web_search"] is True               # the app lets Claude look things up
    assert c.put("/api/config", json={"web_search": False}).json()["web_search"] is False
    play([{"say": "a"}], [{"say": "b"}])
    P.client_for(AgentConfig(provider="claude", claude_model="claude-opus-5-5", effort="low")).create(
        model="qwen3.6", messages=sysuser(), tools=TOOLS)
    P.client_for(AgentConfig(provider="claude", model="claude-sonnet-5-5", claude_model="claude-opus-5-5")).create(
        model="qwen3.6", messages=sysuser(), tools=TOOLS)
    a, b = [x["argv"] for x in seen() if "argv" in x]
    assert a[a.index("--model") + 1] == "claude-opus-5-5" and a[a.index("--effort") + 1] == "low"
    assert b[b.index("--model") + 1] == "claude-sonnet-5-5"                 # the request's local name never wins


def test_a_client_its_caller_dropped_stops_its_waiting_turn(cli):
    import gc
    import time
    play, seen = cli
    play([{"call": [{"name": "qpcr_load", "arguments": {}}]}])
    c = P.CLIChatClient("claude")
    c.create(messages=sysuser(), tools=TOOLS)
    del c
    gc.collect()
    for _ in range(600):                 # the fake CLI is a process: under a loaded test run it answers late
        if [x for x in seen() if "tool" in x]:
            break
        time.sleep(0.05)
    assert "stopped" in [x for x in seen() if "tool" in x][0]["result"]


def test_the_agent_ends_the_clis_turns_when_its_run_ends(tmp_path):
    from benchanalyst import tools as T
    from benchanalyst.agent import Agent, AgentConfig

    class Stub:
        ended = 0

        def end(self):
            Stub.ended += 1
    a = Agent(T.Workspace(tmp_path, tmp_path / "out"), AgentConfig(critic=False), client=Stub())
    a._run = lambda extra="": (_ for _ in ()).throw(RuntimeError("the model went away"))
    with pytest.raises(RuntimeError):
        a.run()
    assert Stub.ended == 1
