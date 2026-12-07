"""v1.5 agent-loop fixes found on the v1.4 check (development data): a model that took a rejected finish for done is told
so; a turn-budget note before the limit; a reminder once the sheet's outputs are written and pass the check."""

from benchanalyst import agent
from benchanalyst.agent import BUDGET_NOTE, NUDGE_REJECTED, OUTPUTS_DONE_NOTE, AgentConfig
from conftest import ScriptedClient


def _task(tmp_path, sheet="# a task\n\nSay done.\n"):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text(sheet)
    return d


def _seen(messages, text):
    return any(m.get("role") == "user" and text in str(m.get("content")) for m in messages)


def test_text_after_a_rejected_finish_gets_the_specific_nudge(tmp_path):
    saw = {}

    def check(messages):
        saw["rejected_nudge"] = _seen(messages, NUDGE_REJECTED.split(":")[0])
        return [("finish", {"report": "Done."})]

    steps = [[("finish", {"report": "The result was 42.7 percent."})],   # an uncited number: refused
             "The analysis is complete and the report has been submitted.",   # a model taking that for done
             check]
    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=10, model="t"),
                         client=ScriptedClient(steps))
    assert saw["rejected_nudge"] and meta["finished"], meta


def test_turn_budget_note_before_the_limit(tmp_path):
    saw = {}

    def check(messages):
        saw["budget"] = _seen(messages, BUDGET_NOTE.split(":")[0]) and _seen(messages, "20 of 32 turns left")
        return [("finish", {"report": "Done."})]

    steps = [[("list_artifacts", {})]] * 12 + [check]
    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=32, model="t"),
                         client=ScriptedClient(steps))
    assert saw["budget"] and meta["finished"], meta


def test_reminder_once_outputs_pass_the_check(tmp_path):
    sheet = "# a task\n\n1. Write `summary.csv` with columns `group,note`.\n"
    saw = {}

    def check(messages):
        saw["outputs"] = _seen(messages, OUTPUTS_DONE_NOTE[:60])
        return [("finish", {"report": "Done."})]

    steps = [[("write_values_csv", {"filename": "summary.csv", "rows": [{"group": "A", "note": "ok"}]})]] + \
        [[("list_artifacts", {})]] * 9 + [check]
    meta = agent.analyze(_task(tmp_path, sheet), tmp_path / "run", AgentConfig(max_turns=30, model="t"),
                         client=ScriptedClient(steps))
    assert saw["outputs"] and meta["finished"], meta
