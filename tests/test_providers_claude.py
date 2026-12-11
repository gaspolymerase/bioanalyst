"""The claude CLI as the calling model (providers.CLIChatClient): a plain model call (its own agent prompt replaced, no
built-in tools, no MCP, no settings, no saved session), the model and effort the config names, the reply's shape
enforced by --json-schema, and every tool given in full."""
import json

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
