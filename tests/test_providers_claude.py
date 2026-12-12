"""The claude CLI as the calling model (providers.CLIChatClient): a plain model call (its own agent prompt replaced, no
built-in tools, no MCP, no settings, no saved session), the model and effort the config names, the reply's shape
enforced by --json-schema, and every tool given in full."""
import json

import pytest

from benchanalyst import providers as P


def test_the_command_is_a_plain_model_call_with_the_model_and_schema():
    c = P.CLIChatClient("claude", effort="high")
    c.model = "claude-sonnet-5-5"
    cmd = c.claude_command()
    assert cmd[1:4] == ["-p", "--output-format", "json"]
    for flag, value in (("--tools", ""), ("--setting-sources", ""), ("--model", "claude-sonnet-5-5"), ("--effort", "high"),
                        ("--system-prompt", P.CLI_SYSTEM), ("--json-schema", P.CLI_SCHEMA)):
        assert cmd[cmd.index(flag) + 1] == value
    assert "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd
    c.model = "qwen3"                         # a local model's name is not passed to the CLI
    assert "--model" not in c.claude_command()


def test_tools_are_given_in_full():
    long = "x" * 2000
    tools = [{"type": "function", "function": {"name": "t", "description": long, "parameters": {
        "type": "object", "properties": {f"p{i}": {"type": "string", "description": "d" * 50} for i in range(30)},
        "required": ["p0"]}}}]
    text = P._prompt([{"role": "user", "content": "hi"}], tools)
    assert long in text and '"p29"' in text and 'required: ["p0"]' in text


def test_structured_replies_become_tool_calls():
    envelope = {"content": "loading", "tool_calls": [{"name": "qpcr_load", "arguments": {"files": ["a.csv"]}}]}
    c = P.CLIChatClient("claude", runner=lambda prompt: json.dumps(envelope))
    r = c.create(model="claude-opus-5-5", messages=[{"role": "user", "content": "go"}],
                 tools=[{"type": "function", "function": {"name": "qpcr_load", "parameters": {}}}])
    m = r.choices[0].message
    assert c.model == "claude-opus-5-5" and m.content == "loading"
    assert [(x.function.name, json.loads(x.function.arguments)) for x in m.tool_calls] == [("qpcr_load", {"files": ["a.csv"]})]


def test_a_plan_limit_reply_stops_the_run_instead_of_reading_as_the_model(monkeypatch):
    import subprocess
    from benchanalyst import providers as P
    c = P.CLIChatClient("claude")
    msg = "You've hit your 5-hour limit · resets 1pm (America/New_York)"
    out = json.dumps({"type": "result", "is_error": True, "result": msg})
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout=out, stderr=""))
    with pytest.raises(P.CLIUsageLimit, match="5-hour limit"):
        c._run_cli("hello")
    ok = json.dumps({"type": "result", "is_error": False, "result": "x",
                     "structured_output": {"content": "the rate limit of the pump was set", "tool_calls": []}})
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=ok, stderr=""))
    assert json.loads(c._run_cli("hello"))["content"].startswith("the rate limit")


def test_chat_box_model_and_effort_reach_the_cli_and_stick(monkeypatch, tmp_path):
    """The chat box's model and effort pickers: PUT /api/config, shown by /api/providers, passed to `claude -p`
    (--model, --effort), kept across a restart; a claude-* model named in the config (the evaluation) still wins."""
    from fastapi.testclient import TestClient
    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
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
    c2 = TestClient(create_app(home, AgentConfig()))                       # a restart keeps the picks
    d2 = c2.get("/api/config").json()
    assert (d2["provider"], d2["claude_model"], d2["effort"]) == ("claude", "claude-opus-5-5", "low")
    cmd = P.client_for(AgentConfig(provider="claude", claude_model="claude-opus-5-5", effort="low")).claude_command()
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5" and cmd[cmd.index("--effort") + 1] == "low"
    cli = P.client_for(AgentConfig(provider="claude", model="claude-sonnet-5-5", claude_model="claude-opus-5-5"))
    cli.runner = lambda prompt: '{"content": "", "tool_calls": []}'
    cli.create(model="qwen3.6", messages=[{"role": "user", "content": "x"}])
    assert cli.model == "claude-sonnet-5-5"                                # the request's local name never wins


def test_web_search_only_when_turned_on_and_what_was_looked_up_is_kept(monkeypatch, tmp_path):
    """The chat box's globe: with it on, `claude -p` gets WebSearch and WebFetch (nothing else) and stream-json, and the
    reply carries what was searched and opened. Off by default in AgentConfig (batch runs, the evaluation), on by
    default in the app, kept across a restart."""
    from fastapi.testclient import TestClient
    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    off = P.client_for(AgentConfig(provider="claude")).claude_command()
    assert off[off.index("--tools") + 1] == "" and "--allowedTools" not in off
    on = P.client_for(AgentConfig(provider="claude", web_search=True))
    cmd = on.claude_command()
    assert cmd[cmd.index("--tools") + 1] == "WebSearch,WebFetch"
    assert cmd[cmd.index("--allowedTools") + 1] == "WebSearch WebFetch"
    assert cmd[cmd.index("--output-format") + 1] == "stream-json" and "--verbose" in cmd
    assert cmd[cmd.index("--system-prompt") + 1] == P.CLI_SYSTEM + P.CLI_WEB
    assert not P.CLIChatClient("codex", web=True).web                     # the codex CLI is not given the web
    stream = "\n".join(json.dumps(e) for e in [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "WebSearch",
                                                       "input": {"query": "fetal lung tip progenitor markers"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content":
            'Links: [{"title":"eLife","url":"https://elifesciences.org/articles/26575"},{"title":"PMC","url":"https://pmc.ncbi.nlm.nih.gov/articles/PMC5555721"}]'}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "WebFetch",
                                                       "input": {"url": "https://elifesciences.org/articles/26575", "prompt": "markers"}}]}},
        {"type": "result", "subtype": "success", "is_error": False,
         "structured_output": {"content": "Tip progenitors are SOX9+ ETV5+.", "tool_calls": []}}])

    class Done:
        returncode, stdout, stderr = 0, stream, ""
    monkeypatch.setattr(P.subprocess, "run", lambda *a, **k: Done)
    tool = {"type": "function", "function": {"name": "scrna_markers", "description": "d", "parameters": {}}}
    ann = {"type": "function", "function": {"name": "scrna_annotate", "description": "d", "parameters": {}}}
    msg = on.create(messages=[{"role": "user", "content": "markers?"}], tools=[tool]).choices[0].message
    assert msg.content.startswith("Tip progenitors are SOX9+ ETV5+.")
    assert 'searched "fetal lung tip progenitor markers" (https://elifesciences.org/articles/26575' in msg.content
    assert "opened https://elifesciences.org/articles/26575." in msg.content
    assert on.last_web[0]["links"][1] == "https://pmc.ncbi.nlm.nih.gov/articles/PMC5555721"
    # a listed tool called natively (the CLI refuses it) still runs, and the reply's words about the refusal go
    native = "\n".join(json.dumps(e) for e in [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t3", "name": "scrna_markers",
                                                       "input": {"arguments": '{"n": 10}'}},
                                                      {"type": "tool_use", "id": "t4", "name": "scrna_annotate",
                                                       "input": {"mapping": '{"3": "tip progenitor"}', "tissue": "{lung}"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t3",
                                                  "content": "<tool_use_error>Error: No such tool available</tool_use_error>"}]}},
        {"type": "result", "subtype": "success", "structured_output": {"content": "The tool was not available, so nothing ran.", "tool_calls": []}}])
    Done.stdout = native
    msg = on.create(messages=[{"role": "user", "content": "markers?"}], tools=[tool, ann]).choices[0].message
    assert [(c.function.name, json.loads(c.function.arguments)) for c in msg.tool_calls] == [
        ("scrna_markers", {"n": 10}), ("scrna_annotate", {"mapping": {"3": "tip progenitor"}, "tissue": "{lung}"})]
    assert "not available" not in (msg.content or "")
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()))
    assert c.get("/api/config").json()["web_search"] is True               # the app lets Claude look things up
    assert c.put("/api/config", json={"web_search": False}).json()["web_search"] is False
    assert TestClient(create_app(home, AgentConfig())).get("/api/config").json()["web_search"] is False
    cl = [p for p in c.get("/api/providers").json()["providers"] if p["id"] == "claude"][0]
    assert cl["web_search"] is False
