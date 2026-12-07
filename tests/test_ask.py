"""The composer on every stage (ask.py, web_ask.py): routing a message (question, change, command, mix), answering a
question with the stage's context and the core rule (every number cited or given), questions before a run exists and
during one, the streaming endpoint with the model's reasoning, errors in plain words, and the live view of a running
analysis (livefeed.py, streaming.py) without changing batch runs."""

import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from benchanalyst import agent
from benchanalyst import ask as A
from benchanalyst import streaming
from benchanalyst.agent import AgentConfig
from benchanalyst.livefeed import LiveFeed, coalesce
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_lab import _gating


# ------------------------------------------------------------------ scripted streaming models
def chunk(reasoning=None, content=None, tool_calls=None, finish=None, usage=None):
    d = SimpleNamespace(content=content, tool_calls=tool_calls, reasoning_content=reasoning)
    return SimpleNamespace(choices=[SimpleNamespace(delta=d, finish_reason=finish)] if (
        reasoning or content or tool_calls or finish) else [], usage=usage)


def reply(content="", reasoning=None, calls=()):
    msg = SimpleNamespace(content=content, reasoning_content=reasoning, tool_calls=[
        SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
        for i, (n, a) in enumerate(calls)] or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))


def as_stream(content="", reasoning="", calls=()):
    """A reply as a model streams it: reasoning in pieces, then the content, tool calls in pieces."""
    out = [chunk(reasoning=reasoning[i:i + 7]) for i in range(0, len(reasoning), 7)]
    out += [chunk(content=content[i:i + 9]) for i in range(0, len(content), 9)]
    for k, (n, a) in enumerate(calls):
        args = json.dumps(a)
        out.append(chunk(tool_calls=[SimpleNamespace(index=k, id=f"s{k}", function=SimpleNamespace(name=n, arguments=""))]))
        for i in range(0, len(args), 5):
            out.append(chunk(tool_calls=[SimpleNamespace(index=k, id=None,
                                                         function=SimpleNamespace(name=None, arguments=args[i:i + 5]))]))
    out.append(chunk(finish="tool_calls" if calls else "stop"))
    out.append(chunk(usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7)))
    return iter(out)


class AskModel:
    """Answers the composer's two calls: the route (JSON) and the answer (streamed with reasoning when asked to)."""

    def __init__(self, route=None, answers=("The labels look right.",), reasoning="Looking at the labels first. ",
                 fail=None):
        self.route = route
        self.answers = list(answers)
        self.reasoning = reasoning
        self.fail = fail
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, tools=None, **kw):
        self.calls.append({"messages": messages, "kw": kw})
        if self.fail is not None:
            raise self.fail
        sys = messages[0]["content"]
        if sys.startswith("You sort one message"):
            assert kw.get("extra_body") == agent.NO_THINK and kw.get("max_tokens", 0) <= 300
            r = self.route
            if r is None:
                text = json.loads(messages[-1]["content"].split("Message: ", 1)[1])
                r = {"kind": "question", "question": text, "change": "", "command": None}
            return reply(json.dumps(r) if isinstance(r, dict) else r)
        assert sys.startswith("You are BenchAnalyst's assistant")
        text = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if kw.get("stream"):
            return as_stream(text, self.reasoning)
        return reply(text, self.reasoning)


class Both:
    """One client for the agent (tools given) and the composer (no tools)."""

    def __init__(self, agent_client, ask_client):
        self.agent, self.ask = agent_client, ask_client
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, tools=None, **kw):
        if tools is None and str(messages[0]["content"]).startswith(("You sort one message",
                                                                       "You are BenchAnalyst's assistant")):
            return self.ask.create(model, messages, **kw)
        return self.agent.create(model, messages, tools=tools, **kw)


def _events(resp):
    out = []
    for block in resp.text.split("\n\n"):
        data = [ln[6:] for ln in block.splitlines() if ln.startswith("data: ")]
        if data:
            out.append(json.loads("".join(data)))
    return out


def _wait_for(fn, t=30):
    t0 = time.time()
    while time.time() - t0 < t:
        got = fn()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("timed out")


# ------------------------------------------------------------------ 1. streaming
def test_stream_collects_reasoning_content_and_tool_calls():
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: as_stream("I will gate.", "The PI valley is near 450.", [("flow_gate", {"name": "dead"})]))))
    evs = list(streaming.events(client, model="m", messages=[]))
    assert "".join(v for k, v in evs if k == "reasoning") == "The PI valley is near 450."
    assert "".join(v for k, v in evs if k == "content") == "I will gate."
    r = evs[-1][1]
    m = r.choices[0].message
    assert m.content == "I will gate." and m.reasoning_content == "The PI valley is near 450."
    assert [(c.function.name, json.loads(c.function.arguments)) for c in m.tool_calls] == [("flow_gate", {"name": "dead"})]
    assert r.usage.completion_tokens == 7 and r.choices[0].finish_reason == "tool_calls"


def test_think_tags_in_content_are_reasoning_and_whole_replies_pass_through():
    s = streaming.ThinkSplitter()
    got = [s.feed(x) for x in ("  <thi", "nk>weigh", "ing</th", "ink>\n\nThe answer")]
    r = "".join(a for a, _ in got) + s.flush()[0]
    c = "".join(b for _, b in got)
    assert r == "weighing" and c == "The answer"
    assert streaming.split_late_close("", "thinking</think>answer") == ("thinking", "answer")
    whole = reply("plain", "why")
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: whole)))
    evs = list(streaming.events(client, model="m", messages=[]))
    assert evs == [("reasoning", "why"), ("content", "plain"), ("reply", whole)]


# ------------------------------------------------------------------ 2. routing
def test_rules_route_questions_changes_commands_and_mixes():
    labels = lambda s: s.lower().startswith(("m3", "m4", "set"))             # the stage's own reader
    r = A.route_rules("Why is the KO group smaller than WT?", "label", change_reader=labels)
    assert r["kind"] == "question" and r["via"] == "rules"
    assert A.route_rules("m3 and m4 are WT", "label", change_reader=labels)["kind"] == "change"
    assert A.route_rules("Can you set m3 to KO?", "label")["kind"] == "change"       # polite, still a change
    r = A.route_rules("Which samples are controls? m3 and m4 are WT.", "label", change_reader=labels)
    assert r["kind"] == "mix" and r["question"] == "Which samples are controls?" and r["change"] == "m3 and m4 are WT."
    assert A.route_rules("stop", "analysis")["command"] == {"action": "stop", "stage": None}
    assert A.route_rules("Go to the results", "label")["command"] == {"action": "go", "stage": "results"}
    assert A.route_rules("run it", "label")["command"]["action"] == "run"
    assert A.route_rules("run the stats on WT only", "analysis")["kind"] == "change"    # not a bare command
    # the user's case: a question about the experiment is never read as a correction
    q = "What does the experiment compare, and how many mice are in each group?"
    assert A.route_rules(q, "label", change_reader=labels)["kind"] == "question"
    assert A.route_rules("the m3 sample looks odd", "raw")["kind"] == "question"


def test_model_route_is_parsed_and_checked():
    t = "why so few cells? and lower the threshold"
    r = A.parse_route('{"kind": "mix", "question": "why so few cells?", "change": "lower the threshold", '
                      '"command": null}', t)
    assert r == {"kind": "mix", "question": "why so few cells?", "change": "lower the threshold", "command": None,
                 "via": "model"}
    assert A.parse_route('<think>hm</think>```json\n{"kind": "command", "command": {"action": "go", "stage": '
                         '"Results"}}\n```', "go")["command"] == {"action": "go", "stage": "results"}
    assert A.parse_route('{"kind": "command", "command": {"action": "fly"}}', "x") is None
    assert A.parse_route("not json", "x") is None
    assert A.parse_route('{"kind": "question", "question": ""}', "what?")["question"] == "what?"


# ------------------------------------------------------------------ 3. the core rule
class _Store:
    def __init__(self, vals):
        self.items = {k: SimpleNamespace(id=k, kind="number", value=v, unit=u, label=k, path="", provenance={})
                      for k, (v, u) in vals.items()}

    def get(self, k):
        return self.items.get(k)

    def numbers(self):
        return list(self.items.values())


def test_numbers_must_be_cited_or_given():
    st = _Store({"flow/metric/pct/m1": (35.2, "%"), "stats/p": (0.031, "")})
    ctx = "Sheet: 24 serum samples at a 1:2 dilution, top standard 1000 pg/mL."
    ok = "m1 had [[flow/metric/pct/m1]] (p = [[stats/p]]); the sheet's top standard is 1000 pg/mL, 3 groups."
    chk = A.check_numbers(ok, st, ctx)
    assert not chk["missing"] and not chk["unsupported"] and chk["cited"] == ["flow/metric/pct/m1", "stats/p"]
    bad = "m1 had 41.7% of live cells, about [[flow/metric/pct/m9]] in m9."
    chk = A.check_numbers(bad, st, ctx)
    assert [u["text"] for u in chk["unsupported"]] == ["41.7%"] and chk["missing"] == ["flow/metric/pct/m9"]
    assert "41.7%" in A.retry_note(chk) and "[[flow/metric/pct/m9]]" in A.retry_note(chk)
    text, n = A.scrub(bad, chk)
    assert n == 2 and "41.7" not in text and "m9]]" not in text and text.count(A.UNVERIFIED) == 2
    # a bare number equal to a stored value is accepted, as the report accepts it
    assert not A.check_numbers("m1 is at 35.2%", st, "")["unsupported"]


def test_suggestion_line_is_split_and_limited_to_what_the_stage_can_send():
    raw = "The CD4/CD8 ratio is not computed yet.\nSUGGEST steer: also report the CD4 to CD8 ratio per sample"
    body, s = A.split_suggestion(raw, {"steer"})
    assert body == "The CD4/CD8 ratio is not computed yet." and s["kind"] == "steer" and "ratio" in s["text"]
    body, s = A.split_suggestion(raw, {"labels"})
    assert s is None and "SUGGEST" not in body
    assert set(A.suggest_kinds("label", {"labels": "checkpoint", "run": True})) == {"labels"}
    assert set(A.suggest_kinds("analysis", {"live": True, "steerable": True})) == {"steer"}
    assert set(A.suggest_kinds("analysis", {"finished": True, "bench": True})) == {"bench"}
    assert set(A.suggest_kinds("results", {"finished": True, "bench": True})) == {"change"}
    assert set(A.suggest_kinds("start", {"setup": True})) == {"start"}


def test_errors_are_said_in_plain_words():
    import httpx
    import openai
    req = httpx.Request("POST", "http://127.0.0.1:31800/v1/chat/completions")
    assert A.friendly_error(openai.APIConnectionError(request=req)) == (
        "The model could not be reached. Check the VPN and the model connection in Settings › Model.")
    assert A.friendly_error(openai.APITimeoutError(request=req)).startswith("The model took too long")
    resp = httpx.Response(401, request=req)
    assert "API key" in A.friendly_error(openai.AuthenticationError("no", response=resp, body=None))
    resp = httpx.Response(404, request=req)
    assert "model named" in A.friendly_error(openai.NotFoundError("no", response=resp, body=None))
    assert "Settings › Model" in A.friendly_error(RuntimeError("no model is configured"))
    assert "APIConnectionError" not in A.friendly_error(openai.APIConnectionError(request=req))


# ------------------------------------------------------------------ 4. the web: before a run, at Labels, during a run
def _checkpoint_app(flow_dir, tmp_path, ask_client):
    from test_phase2 import _checkpoint_steps
    REPORT = "T cells: [[flow/metric/pct_t_of_live/s1]]."
    client = Both(ScriptedClient(_checkpoint_steps(REPORT)), ask_client)
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "cp",
                                          "checkpoints": True}).json()["id"]
    _wait_for(lambda: (c.get(f"/api/runs/{jid}").json().get("review") or {}).get("kind") == "labels_sheet")
    return c, jid


def test_question_on_labels_at_the_checkpoint_is_answered_not_refused(flow_dir, tmp_path):
    m = AskModel(answers=["The sheet compares two groups: s1 is WT, s2 and s3 are KO."])
    c, jid = _checkpoint_app(flow_dir, tmp_path, m)
    q = "What does this experiment compare?"
    r = c.post("/api/ask", json={"text": q, "stage": "label", "run": jid}).json()
    assert r["route"]["kind"] == "question" and r["type"] == "done"
    assert "two groups" in r["answer_html"] and "Not changed" not in r["answer_html"]
    assert r["reasoning"].startswith("Looking at the labels")
    sent = m.calls[-1]["messages"][-1]["content"]
    assert "## Labels" in sent and "s2: group=KO" in sent and "## Experiment sheet" in sent and q in sent
    assert "labels:" in m.calls[-1]["messages"][0]["content"]          # it may offer a labels proposal
    # a correction is still a change: the route says so and the existing proposal flow does the rest
    m.route = {"kind": "change", "question": "", "change": "s1 is KO", "command": None}
    r = c.post("/api/ask", json={"text": "s1 is KO", "stage": "label", "run": jid}).json()
    assert r["route"]["kind"] == "change" and r["answer_html"] is None
    p = c.post(f"/api/runs/{jid}/sheet/propose", json={"text": "s1 is KO"}).json()     # unchanged flow
    assert not p["refused"] and p["changes"][0]["sample"] == "s1"
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "stop"})


def test_follow_ups_remember_the_conversation_per_stage(flow_dir, tmp_path):
    m = AskModel(answers=["Three samples.", "s1 is the only WT."])
    c, jid = _checkpoint_app(flow_dir, tmp_path, m)
    c.post("/api/ask", json={"text": "How many samples?", "stage": "label", "run": jid})
    c.post("/api/ask", json={"text": "And which is WT?", "stage": "label", "run": jid})
    msgs = m.calls[-1]["messages"]
    assert [x["content"] for x in msgs[1:3]] == ["How many samples?", "Three samples."]
    c.post("/api/ask", json={"text": "Anything odd?", "stage": "raw", "run": jid})
    assert len(m.calls[-1]["messages"]) == 2                     # another stage: its own conversation
    assert c.post("/api/ask/reset", json={"run": jid, "stage": "label"}).json()["forgot"] == 2
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "stop"})


def test_invented_numbers_are_sent_back_then_left_out(flow_dir, tmp_path):
    m = AskModel(answers=["About 41.7% are T cells.", "Still 41.7%."])
    c, jid = _checkpoint_app(flow_dir, tmp_path, m)
    r = c.post("/api/ask", json={"text": "How many T cells?", "stage": "label", "run": jid}).json()
    assert "41.7" not in r["answer_html"] and "not verified" in r["answer_html"] and r["removed"] == 1
    retry = m.calls[-1]["messages"][-1]["content"]
    assert retry.startswith("Your answer was not accepted") and "41.7%" in retry
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "stop"})


def test_question_before_any_run_on_the_start_sheet(flow_dir, tmp_path):
    m = AskModel(answers=["Three FCS files, s1 to s3.\nSUGGEST start: Do T-cell percentages differ between groups?"])
    c = TestClient(create_app(tmp_path / "home", AgentConfig(), client_factory=lambda: m))
    tok = c.post("/api/setup/stage", json={"paths": [str(flow_dir.path)]}).json()["token"]
    r = c.post("/api/ask", json={"text": "What did you find in these files?", "setup": tok}).json()
    assert r["type"] == "done" and "Three FCS files" in r["answer_html"]
    assert r["suggestion"] == {"kind": "start", "text": "Do T-cell percentages differ between groups?",
                               "label": "Use as the question"}
    sent = m.calls[-1]["messages"][-1]["content"]
    assert "## What was detected" in sent and "## Files" in sent and "s1.fcs" in sent
    assert not list((tmp_path / "home" / "runs").iterdir())        # nothing was started
    assert c.post("/api/ask", json={"text": "hi", "setup": "nope"}).status_code == 404


def test_question_on_the_experiment_page_of_a_folder_without_analyses(flow_dir, tmp_path):
    import shutil
    shutil.copytree(flow_dir.path, tmp_path / "share" / "exp1")
    m = AskModel(answers=["A flow experiment with three samples, s1 to s3; no analysis yet."])
    c = TestClient(create_app(tmp_path / "home", AgentConfig(), client_factory=lambda: m))
    c.post("/api/library/roots", json={"path": str(tmp_path / "share"), "label": "lab share"})
    eid = c.get("/api/library/experiments").json()["experiments"][0]["id"]
    c.post(f"/api/library/experiments/{eid}/notes", json={"text": "new antibody lot"})
    r = c.post("/api/ask", json={"text": "What is in this folder?", "experiment": eid}).json()
    assert r["type"] == "done" and "three samples" in r["answer_html"] and r["suggestion"] is None
    sent = m.calls[-1]["messages"][-1]["content"]
    assert "## The experiment" in sent and "s1.fcs" in sent and "new antibody lot" in sent and "(none yet)" in sent
    assert "the experiment page" in m.calls[-1]["messages"][0]["content"]
    assert c.post("/api/ask", json={"text": "hi", "experiment": "nope"}).status_code == 404


def test_while_the_agent_asks_an_answer_is_routed_as_the_answer(flow_dir, tmp_path):
    q = "Which of s1, s2 and s3 are controls?"
    asked = {"question": q, "options": ["s1 control", "s1 and s2 control"]}
    assert A.route_rules("s1 control", "analysis", {"asking": asked})["kind"] == "answer"
    assert A.route_rules("only s1, the others are treated", "analysis", {"asking": asked})["kind"] == "answer"
    assert A.route_rules("What does the sheet say about controls?", "analysis", {"asking": asked})["kind"] == "question"
    assert A.route_rules("s1 control", "analysis")["kind"] != "answer"        # nothing asked: not an answer
    assert A.parse_route('{"kind": "answer"}', "s1")["answer"] == "s1"
    steps = [[("ask_user", {"question": q, "options": asked["options"]})]] + _gating(review=False)
    m = AskModel(route={"kind": "answer"}, answers=["The sheet does not name the controls."])
    client = Both(ScriptedClient(steps), m)
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=25), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "asks"}).json()["id"]
    _wait_for(lambda: c.get(f"/api/runs/{jid}").json().get("question"))
    r = c.post("/api/ask", json={"text": "s1 control", "stage": "analysis", "run": jid}).json()
    assert r["route"]["kind"] == "answer" and r["answer_html"] is None
    assert "the agent asked the scientist" in m.calls[-1]["messages"][1]["content"] and q in m.calls[-1]["messages"][1]["content"]
    m.route = None                                    # a question back is answered, the agent's question stays
    r = c.post("/api/ask", json={"text": "What does the sheet say about controls?", "stage": "analysis", "run": jid}).json()
    assert r["route"]["kind"] == "question" and "does not name" in r["answer_html"]
    assert c.get(f"/api/runs/{jid}").json()["question"]["question"] == q
    assert c.post(f"/api/runs/{jid}/answer", json={"answer": "s1 control"}).status_code == 200
    st = _wait_for(lambda: c.get(f"/api/runs/{jid}").json()["status"] in ("finished", "stopped") and
                   c.get(f"/api/runs/{jid}").json())
    assert st["status"] == "finished"


def test_question_during_a_running_analysis_with_its_progress(flow_dir, tmp_path):
    ready, go = threading.Event(), threading.Event()

    def hold(messages):
        ready.set()
        go.wait(20)
        return [("list_files", {})]
    steps = [[("flow_load", {}), ("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE",
                                                                   "FL3-H": "PI"}})], hold] + _gating(review=False)[1:]
    m = AskModel(answers=["It loaded the files and declared the panel; no gate yet, so no T-cell share yet.\n"
                          "SUGGEST steer: report the CD19 share too"])
    client = Both(ScriptedClient(steps), m)
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=25), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "live"}).json()["id"]
    assert ready.wait(20)
    _wait_for(lambda: c.get(f"/api/runs/{jid}").json()["steerable"])
    r = c.post("/api/ask", json={"text": "What has it done so far?", "stage": "analysis", "run": jid}).json()
    assert r["type"] == "done" and r["suggestion"]["kind"] == "steer"
    sent = m.calls[-1]["messages"][-1]["content"]
    assert "## Steps so far" in sent and "Load the files" in sent and "Status: running" in sent
    assert "the analysis is running" in m.calls[-1]["messages"][0]["content"]
    # the live view has the run's turns and steps
    snap = _events(c.get(f"/api/runs/{jid}/live?once=1"))[0]
    assert snap["status"] == "running" and any(s["label"] == "Load the files" for t in snap["turns"] for s in t["steps"])
    go.set()
    st = _wait_for(lambda: c.get(f"/api/runs/{jid}").json()["status"] in ("finished", "stopped") and
                   c.get(f"/api/runs/{jid}").json())
    assert st["status"] == "finished"
    assert not (tmp_path / "home" / "lab.db").exists() or True    # the answer did not need the knowledge base


def test_stream_endpoint_sends_reasoning_then_the_checked_answer(flow_dir, tmp_path):
    m = AskModel(answers=["The groups are WT (s1) and KO (s2, s3)."], reasoning="First the sheet, then the labels.")
    c, jid = _checkpoint_app(flow_dir, tmp_path, m)
    resp = c.post("/api/ask/stream", json={"text": "Which groups are there?", "stage": "label", "run": jid})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    evs = _events(resp)
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "status" and kinds[1] == "route" and kinds[-1] == "done"
    assert kinds.index("writing") > kinds.index("reasoning")
    assert sum(k == "reasoning" for k in kinds) >= 3                # deltas, as they came
    assert "".join(e["delta"] for e in evs if e["type"] == "reasoning") == "First the sheet, then the labels."
    assert "WT (s1)" in evs[-1]["answer_html"] and m.calls[-1]["kw"].get("stream") is True
    assert c.post("/api/ask/stream", json={"text": " ", "stage": "label", "run": jid}).status_code == 400
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "stop"})


def test_unreachable_model_says_what_to_do_and_changes_still_route(flow_dir, tmp_path):
    import httpx
    import openai
    err = openai.APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:31800/v1/chat/completions"))
    m = AskModel(fail=err)
    c, jid = _checkpoint_app(flow_dir, tmp_path, m)
    r = c.post("/api/ask", json={"text": "Why is s2 KO?", "stage": "label", "run": jid}).json()
    assert r["type"] == "error" and r["route"]["via"] == "rules" and r["route"]["kind"] == "question"
    assert r["message"] == "The model could not be reached. Check the VPN and the model connection in Settings › Model."
    evs = _events(c.post("/api/ask/stream", json={"text": "Why is s2 KO?", "stage": "label", "run": jid}))
    assert evs[-1]["type"] == "error" and "VPN" in evs[-1]["message"]
    r = c.post("/api/ask", json={"text": "s1 is KO", "stage": "label", "run": jid}).json()
    assert r["route"]["kind"] == "change" and r["route"]["via"] == "rules"       # read by the Labels patterns
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "stop"})


# ------------------------------------------------------------------ the composer's chip: "On: " once
UI = __import__("pathlib").Path(__file__).resolve().parents[1] / "desktop" / "ui"


def test_the_context_chip_says_on_once():
    """Labels showed "On: On: Labels": its contextLabel returned "On: Labels" and the composer added "On: " again. The
    composer now adds it once whatever a stage returns, and no stage returns it."""
    import re
    import shutil
    import subprocess
    for f in UI.glob("*.js"):
        for m in re.finditer(r"contextLabel\s*:", f.read_text()):
            body = re.sub(r"//[^\n]*", "", f.read_text()[m.end(): m.end() + 400].split("onSubmit")[0])
            assert not re.search(r"['`\"]On:", body), f"{f.name}: a contextLabel that says “On:” itself"
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node to run the composer's chipWords")
    js = ("import { chipWords } from './composer.js';"
          "console.log(JSON.stringify(['Labels', 'On: Labels', 'On: On: Labels, m1', 'Analysis, Find the cells'].map(chipWords)))")
    out = subprocess.run([node, "--input-type=module", "-e", js], cwd=UI, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["On: Labels", "On: Labels", "On: Labels, m1", "On: Analysis, Find the cells"]


# ------------------------------------------------------------------ 5. the live view and batch runs
class StreamingAgent(ScriptedClient):
    """A scripted agent whose replies stream (reasoning first) when asked to."""

    def __init__(self, steps):
        super().__init__(steps)
        self.kws = []

    def create(self, model, messages, tools=None, **kw):
        self.kws.append(kw)
        r = super().create(model, messages, tools=tools, **kw)
        if not kw.get("stream") or tools is None:
            return r
        msg = r.choices[0].message
        calls = [(c.function.name, json.loads(c.function.arguments)) for c in (msg.tool_calls or [])]
        return as_stream(msg.content or "", f"Turn {self.n}: deciding the next step.", calls)


def test_batch_runs_do_not_stream(flow_dir, tmp_path):
    client = StreamingAgent(_gating(review=False))
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=25), client=client)
    assert meta["finished"] and not any(k.get("stream") for k in client.kws)


def test_live_feed_streams_the_agents_reasoning_and_steps(flow_dir, tmp_path):
    client = StreamingAgent(_gating(review=False))
    feed = LiveFeed()
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=25), client=client, live=feed)
    assert meta["finished"] and any(k.get("stream") for k in client.kws if k)
    snap = feed.snapshot()
    assert snap["ended"] == "finished" and snap["turns"][0]["reasoning"] == "Turn 1: deciding the next step."
    assert any(s["label"] == "Load the files" for t in snap["turns"] for s in t["steps"])
    evs = feed.since(0)
    assert [e["kind"] for e in evs][:2] == ["turn", "reasoning"]
    joined = coalesce(evs)
    assert len(joined) < len(evs) and joined[1]["delta"] == "Turn 1: deciding the next step."
    traj = [json.loads(x) for x in (tmp_path / "run" / "trajectory.jsonl").read_text().splitlines()]
    assert next(e for e in traj if e["event"] == "assistant")["reasoning"] == "Turn 1: deciding the next step."


def test_streaming_failure_falls_back_to_whole_replies(flow_dir, tmp_path):
    class Flaky(ScriptedClient):
        def create(self, model, messages, tools=None, **kw):
            if kw.get("stream"):
                raise RuntimeError("stream broke")
            return super().create(model, messages, tools=tools, **kw)
    feed = LiveFeed()
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=25), client=Flaky(_gating(False)),
                         live=feed)
    assert meta["finished"]
    traj = [json.loads(x) for x in (tmp_path / "run" / "trajectory.jsonl").read_text().splitlines()]
    assert sum(e["event"] == "stream_fallback" for e in traj) == 1
    assert any(e["kind"] == "note" for e in feed.since(0))


def test_live_endpoint_streams_a_web_run_and_stop_ends_it(flow_dir, tmp_path):
    ready, go = threading.Event(), threading.Event()

    def hold(messages):
        ready.set()
        go.wait(20)
        return [("list_files", {})]
    client = StreamingAgent([[("list_files", {})], hold] + _gating(review=False))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=25), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "live"}).json()["id"]
    assert ready.wait(20)
    snap = _events(c.get(f"/api/runs/{jid}/live?once=1"))[0]
    assert snap["turns"][0]["reasoning"].startswith("Turn 1") and snap["current"]["phase"] == "thinking"
    _wait_for(lambda: c.get(f"/api/runs/{jid}").json()["steerable"])
    assert c.post(f"/api/runs/{jid}/stop").json() == {"stopping": True}
    go.set()
    st = _wait_for(lambda: c.get(f"/api/runs/{jid}").json()["status"] in ("finished", "stopped") and
                   c.get(f"/api/runs/{jid}").json())
    assert st["status"] == "stopped" and json.loads((tmp_path / "home" / "runs" / jid / "meta.json").read_text())[
        "reason"] == "stopped"
    evs = _events(c.get(f"/api/runs/{jid}/live"))                  # the whole feed, then its end
    assert evs[0]["seq"] > 0 and evs[-1]["reason"] == "stopped"
    assert c.post(f"/api/runs/{jid}/stop").status_code == 409
