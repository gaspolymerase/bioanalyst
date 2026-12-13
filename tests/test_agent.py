import json

import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst.agent import AgentConfig, RemoteEndpointRefused, check_local
from conftest import ScriptedClient

PANEL = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}


def _steps(report):
    return [
        [("read_file", {"name": "task.md"})],
        "Let me look at the files first.",                      # a text-only turn gets a nudge
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("flow_channel_summary", {"channel": "PI"})],
        [("flow_gate", {"name": "dead", "parent": "root",
                        "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live",
                        "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]}),
         ("flow_gate", {"name": "B", "parent": "live",
                        "rules": [{"channel": "CD3", "op": "<", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}}),
         ("flow_write_assignments", {"filename": "predictions.csv", "populations": ["dead", "T", "B"]})],
        [("verify", {})],
        [("finish", {"report": report})],
    ]


def test_scripted_run_end_to_end(flow_dir, tmp_path):
    good = ("Dead cells were removed on PI, then T cells were gated on CD3 within live cells. "
            "T cells were [[flow/metric/pct_t_of_live/s1]], [[flow/metric/pct_t_of_live/s2]] and "
            "[[flow/metric/pct_t_of_live/s3]] of live cells in the 3 samples.")
    bad = good + " This is about 12.7% higher than last year."
    steps = _steps(bad)
    steps.append([("finish", {"report": good})])
    client = ScriptedClient(steps)
    out = tmp_path / "run"
    meta = agent.analyze(flow_dir.path, out, AgentConfig(max_turns=20), client=client)
    assert meta["finished"] and meta["reason"] == "finished"
    assert meta["tool_errors"] == 1          # the rejected first finish
    s = pd.read_csv(out / "summary.csv")
    for subj, lab in flow_dir.truth.items():
        live = lab != "dead"
        want = 100 * (lab[live] == "T").mean()
        assert abs(s.set_index("subject").loc[subj, "pct_t_of_live"] - want) < 1.0
    rep = (out / "report.md").read_text()
    assert "[[" not in rep and "Data-quality findings" in rep and "12.7" not in rep
    assert (out / "reproduce.py").exists() and json.loads((out / "recipe.json").read_text())["flow"]["ops"]
    traj = [json.loads(l) for l in (out / "trajectory.jsonl").read_text().splitlines()]
    assert traj[0]["event"] == "start" and traj[-1]["event"] == "end"
    # the nudge after the text-only turn reached the model
    assert any(m["role"] == "user" and "Continue with a tool call" in m["content"]
               for m in client.seen[-1])


def test_finish_requires_acknowledged_findings(flow_dir, tmp_path):
    import shutil
    d = tmp_path / "dup"
    shutil.copytree(flow_dir.path, d)
    shutil.copy(d / "s1.fcs", d / "s2.fcs")
    report = "T cells: [[flow/metric/pct_t_of_live/s1]]."
    steps = _steps(report)
    # first finish is refused (open duplicate finding); then the agent excludes and acknowledges
    steps.append([("exclude_samples", {"samples": ["s1", "s2"], "reason": "s1 and s2 are the same file"}),
                  ("acknowledge", {"key": "flow.duplicate_file:s1,s2", "handling": "both excluded"})])
    steps.append([("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})])
    steps.append([("finish", {"report": "T cells in s3: [[flow/metric/pct_t_of_live/s3]]."})])
    meta = agent.analyze(d, tmp_path / "run", AgentConfig(max_turns=25), client=ScriptedClient(steps))
    assert meta["finished"]
    s = pd.read_csv(tmp_path / "run" / "summary.csv").set_index("subject")
    assert pd.isna(s.loc["s1", "pct_t_of_live"]) and "excluded" in s.loc["s2", "note"]
    rep = (tmp_path / "run" / "report.md").read_text()
    assert "flow.duplicate_file" in rep and "both excluded" in rep


def test_remote_endpoints_are_refused():
    check_local("http://127.0.0.1:31800/v1")
    check_local("http://localhost:11434/v1")
    check_local("http://10.37.1.5:31800/v1")
    with pytest.raises(RemoteEndpointRefused):
        check_local("http://8.8.8.8/v1")


def test_scripted_elisa_run_and_replay(tmp_path):
    import subprocess
    import sys
    from benchanalyst.synth_elisa import make_plate, truth_path
    task = tmp_path / "plate"
    make_plate(task, seed=7, plant=("bad_replicate",), dilution=2)

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "elisa/plate/fit"})]

    steps = [
        [("read_file", {"name": "task.md"})],
        [("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv",
                            "standards_file": "standards.csv", "dilution": 2, "name": "plate"})],
        [("write_elisa_csv", {"filename": "concentrations.csv", "plate": "plate"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": "The 4PL fit had R^2 [[elisa/plate/fit/r2]]; the quantifiable range is "
                               "[[elisa/plate/lloq]] to [[elisa/plate/uloq]]. S01: [[elisa/plate/S01/status]]."})],
    ]
    out = tmp_path / "run"
    meta = agent.analyze(task, out, AgentConfig(max_turns=10), client=ScriptedClient(steps))
    assert meta["finished"], meta
    got = pd.read_csv(out / "concentrations.csv").merge(pd.read_csv(truth_path(task)), on="sample")
    ok = got[got.status == "ok"]
    assert ((ok.conc - ok.true_conc).abs() / ok.true_conc).median() < 0.1
    assert "elisa.high_replicate_cv" in (out / "report.md").read_text()
    rep = subprocess.run([sys.executable, str(out / "reproduce.py"), str(task), str(tmp_path / "rep")],
                         capture_output=True, text=True)
    assert rep.returncode == 0, rep.stderr
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text()) if x["kind"] == "number"}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number"}
    assert a == b


def test_critic_block_sends_report_back_once(flow_dir, tmp_path):
    from benchanalyst.critic import parse_issues
    claim = "T cells are significantly higher in s3."
    report = "T cells: [[flow/metric/pct_t_of_live/s1]] and [[flow/metric/pct_t_of_live/s3]]. " + claim
    steps = _steps(report)
    steps.insert(1, [("ask_user", {"question": "Which sample is the control?"})])
    steps.append([("finish", {"report": "T cells: [[flow/metric/pct_t_of_live/s1]] and "
                                        "[[flow/metric/pct_t_of_live/s3]]; no test was run."})])
    client = ScriptedClient(steps)
    client.critic_reply = ('Here you go: {"issues": [{"severity": "block", "claim": "%s", '
                           '"problem": "significance claimed without a test"}]}' % claim)
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=20), client=client)
    assert meta["finished"] and len(client.critic_prompts) == 1
    assert "pct_t_of_live/s3" in client.critic_prompts[0] and "Excluded samples" in client.critic_prompts[0]
    rep = (tmp_path / "run" / "report.md").read_text()
    assert "significantly" not in rep.split("## Data-quality")[0]
    assert "Reviewer notes" in rep and "Which sample is the control?" in rep
    assert parse_issues("no json here") == [] and parse_issues('{"issues": [{"problem": "x"}]}')[0]["severity"] == "warn"


def test_real_run_failure_patterns(flow_dir, tmp_path):
    """From the first Qwen run on the planted HSCT copy: the model excluded two samples and gated
    only the rest, wrote '>>' for '>', echoed channel labels as 'FL3-H (PI)', passed metric IDs
    where names were expected, repeated a failing call, and had a reply cut off by length."""
    from types import SimpleNamespace
    keep = ["s1", "s3"]
    steps = [
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("exclude_samples", {"samples": ["s2"], "reason": "planted problem"})],
        [("flow_channel_summary", {"channel": "FL3-H (PI)", "samples": keep})],
        [("flow_gate", {"name": "live", "parent": "root", "samples": keep,
                        "rules": [{"channel": "FL3-H", "op": "<", "threshold": 500}]})],
        [("flow_gate", {"name": "T", "parent": "live", "samples": keep,
                        "rules": [{"channel": "FL1-H", "op": ">>", "threshold": 400}]})],
        [("flow_combine", {"name": "dead", "include": ["root"], "exclude": ["live"]})],
        [("flow_combine", {"name": "nonT", "include": ["live"], "exclude": ["T"]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("write_elisa_csv", {"filename": "summary.csv", "plate": "s1,1,2"})],
        [("write_elisa_csv", {"filename": "summary.csv", "plate": "s1,1,2"})],
        "length-cut",
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "flow/metric/pct_t_of_live"}}),
         ("flow_write_assignments", {"filename": "predictions.csv", "populations": ["dead", "T", "nonT"]})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "caveat"})
                   for f in json.loads(m[-1]["content"])["open_findings"]] or [("flow_tree", {})],
        [("finish", {"report": "T cells: [[flow/metric/pct_t_of_live/s1]] and [[flow/metric/pct_t_of_live/s3]]."})],
    ]
    client = ScriptedClient(steps)
    orig = client.create

    def create(model, messages, tools=None, **kw):
        r = orig(model, messages, tools, **kw)
        if tools is not None and r.choices[0].message.content == "length-cut":
            r.choices[0].finish_reason = "length"
            r.choices[0].message.content = ""
        return r
    client.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    out = tmp_path / "run"
    meta = agent.analyze(flow_dir.path, out, AgentConfig(max_turns=25), client=client)
    assert meta["finished"], meta
    assert meta["tool_errors"] == 2              # only the two bogus write_elisa_csv calls
    msgs = client.seen[-1]
    assert any(m["role"] == "tool" and "exactly this call 2 times" in m["content"] for m in msgs)
    assert any(m["role"] == "user" and "cut off" in m["content"] for m in msgs)
    s = pd.read_csv(out / "summary.csv").set_index("subject")
    assert s.loc["s2", "note"].startswith("excluded") and not pd.isna(s.loc["s1", "pct_t_of_live"])
    p = pd.read_csv(out / "predictions.csv")
    assert set(p[p.subject == "s2"].population) == {"not_gated"}


def test_ablations(flow_dir, tmp_path):
    from benchanalyst import tools as T
    assert {"verify", "acknowledge"}.isdisjoint(s["function"]["name"] for s in T.schemas({"no_verifier"}))
    bad = "T cells were 99.9% of everything."
    client = ScriptedClient([
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("flow_gate", {"name": "dead", "parent": "root",
                        "rules": [{"channel": "PI", "op": ">", "threshold": 999}]})],   # replaced by 'auto'
        [("finish", {"report": bad})],
    ])
    cfg = AgentConfig(max_turns=5, ablate=("no_verifier", "no_citation_check", "fixed_defaults"))
    meta = agent.analyze(flow_dir.path, tmp_path / "run", cfg, client=client)
    assert meta["finished"] and meta["ablate"] == ["fixed_defaults", "no_citation_check", "no_verifier"]
    rec = json.loads((tmp_path / "run" / "recipe.json").read_text())
    assert rec["flow"]["ops"][-1]["rules"][0]["threshold"] == "auto"
    assert client.critic_prompts == []                          # no critic without the verifier
    with pytest.raises(ValueError):
        agent.analyze(flow_dir.path, tmp_path / "r2", AgentConfig(ablate=("no_tools",)), client=ScriptedClient([]))


def test_a_model_that_does_not_answer_stops_the_run_with_what_to_do(flow_dir, tmp_path):
    # Found by hand (2026-12-12): with no model server, Analyze stopped at once on "APIConnectionError: Connection
    # error." and said nothing about what to do next.
    import httpx
    import openai

    class Down:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    raise openai.APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:31800/v1/x"))
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=3), client=Down())
    assert not meta["finished"]
    assert meta["reason"].startswith("error: APIConnectionError")
    assert "could not be reached" in meta["reason"] and "by hand" in meta["reason"]
