"""v1.6 (eval/AGENT-DIAGNOSIS-2.md): data-quality checks the tools run whatever the model does, their findings
acknowledged and named in the report, and agent-loop changes that save turns and time. No model: scripted clients."""

import json
import shutil
import time as _time
from types import SimpleNamespace

import numpy as np
import pytest

from benchanalyst import agent, verifier
from benchanalyst import tools as T
from benchanalyst.agent import FINAL_NOTE, NO_THINK, STALL_NOTE, TIME_NOTE, AgentConfig
from benchanalyst.findings import DATA_QUALITY, Finding, mentioned
from conftest import CHANNELS, STAINS, ScriptedClient, synth_sample, write_fcs


# ------------------------------------------------------------------ data
def _flow_folder(tmp_path, n=4, seed=3, sheet=None, fracs=None):
    rng = np.random.default_rng(seed)
    d = tmp_path / "flow"
    d.mkdir()
    for i in range(1, n + 1):
        x, _ = synth_sample(rng, frac_t=fracs[i - 1] if fracs else 0.3 + 0.1 * i)
        write_fcs(d / f"s{i}.fcs", x)
    (d / "task.md").write_text(sheet or "# Flow task\n\nFour files s1-s4. Panel: FL1-H CD3 FITC, FL2-H CD19 PE, "
                                         "FL3-H PI.\n\nReport % T cells of live in `summary.csv` with columns "
                                         "`subject,pct_t_of_live`.\n")
    return d


def _planted_like(tmp_path):
    """The eval-v1.1 HSCT planted copy's three problems on synthetic files: s2 a byte copy of s1, PI dead (all
    zeros) in s3, the stain names of FL1-H and FL2-H swapped in s4's keywords (data unchanged)."""
    d = _flow_folder(tmp_path)
    shutil.copy(d / "s1.fcs", d / "s2.fcs")
    rng = np.random.default_rng(9)
    x, _ = synth_sample(rng)
    x[:, 2] = 0
    write_fcs(d / "s3.fcs", x)
    x, _ = synth_sample(rng, frac_t=0.6)
    write_fcs(d / "s4.fcs", x, stains=[STAINS[1], STAINS[0], STAINS[2]])
    return d


def _load(d, tmp_path, sheet=True):
    ws = T.Workspace(d, tmp_path / "run")
    if sheet:
        ws.sheet_text = (d / "task.md").read_text()
    return ws


def _codes(findings):
    return {(f.code, tuple(f.samples)) for f in findings}


# ------------------------------------------------------- deterministic checks
def test_preflight_finds_the_three_planted_problems_with_no_model_and_no_panel(tmp_path):
    ws = _load(_planted_like(tmp_path), tmp_path)
    found = verifier.preflight(ws)
    keys = {ws.findings.key(f): f for f in found}
    assert keys["flow.duplicate_file:s1,s2"].evidence["identical_file_checksum"] is True
    assert keys["flow.dead_channel:s3"].evidence["channel"] == "FL3-H"
    pm = keys["flow.panel_mismatch:s4"]
    assert pm.evidence["swapped"] == [["FL1-H", "FL2-H"]], pm.evidence
    assert ws.flow is None                      # the model's own flow_load is untouched
    assert all(f.severity in ("warn", "block") for f in keys.values() if f.code in DATA_QUALITY)


def test_clean_files_raise_none_of_the_new_checks(tmp_path):
    ws = _load(_flow_folder(tmp_path), tmp_path)
    found = verifier.preflight(ws)
    new = {"flow.background_only", "flow.channels_swapped", "flow.panel_mismatch", "flow.acquisition_differs",
           "intake.duplicate_file", "flow.duplicate_file", "flow.dead_channel"}
    assert not [f for f in found if f.code in new], [(f.code, f.samples) for f in found]


def test_constant_nonzero_channel_is_dead(tmp_path):
    d = _flow_folder(tmp_path)
    rng = np.random.default_rng(4)
    x, _ = synth_sample(rng)
    x[:, 1] = 512.0
    write_fcs(d / "s2.fcs", x)
    ws = _load(d, tmp_path)
    T.execute(ws, "flow_load", {})
    dead = [f for f in ws.findings.items if f.code == "flow.dead_channel"]
    assert [(f.samples, f.evidence["channel"], f.evidence["constant"]) for f in dead] == [(["s2"], "FL2-H", True)]


def test_failed_stain_that_is_noise_around_zero_is_flagged(tmp_path):
    """Not all zeros (so flow.dead_channel misses it): background noise centred on 0 where the others have signal."""
    d = _flow_folder(tmp_path)
    rng = np.random.default_rng(5)
    x, _ = synth_sample(rng)
    x[:, 2] = rng.normal(0, 15, len(x))
    with open(d / "s3.fcs", "wb") as fh:          # negatives allowed, as after compensation
        import flowio
        flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=CHANNELS,
                          opt_channel_names=STAINS, metadata_dict={"$CYT": "test"})
    ws = _load(d, tmp_path)
    T.execute(ws, "flow_load", {})
    bg = [f for f in ws.findings.items if f.code == "flow.background_only"]
    assert [(f.samples, f.evidence["channel"], f.severity) for f in bg] == [(["s3"], "FL3-H", "warn")]


def test_swapped_channel_data_is_flagged_although_names_agree(tmp_path):
    """Wells of one stimulation (as the planted CD4/CD8a well): the swap stands out against the spread between
    files."""
    d = _flow_folder(tmp_path, fracs=[0.7] * 4)
    rng = np.random.default_rng(6)
    x, _ = synth_sample(rng, frac_t=0.7)
    write_fcs(d / "s4.fcs", x[:, [1, 0, 2]])      # CD3 data on FL2-H, CD19 data on FL1-H; names unchanged
    ws = _load(d, tmp_path)
    T.execute(ws, "flow_load", {})
    sw = [f for f in ws.findings.items if f.code == "flow.channels_swapped"]
    assert [(f.samples, sorted(f.evidence["channels"])) for f in sw] == [(["s4"], ["FL1-H", "FL2-H"])]


def test_populations_that_differ_between_samples_are_not_a_swap(tmp_path):
    """s1 has more B than T cells, the others more T than B: its CD3 channel looks like the others' CD19 by quartiles
    alone. The spread between the other files is as large, so it is biology, not a swap."""
    ws = _load(_flow_folder(tmp_path, fracs=[0.25, 0.55, 0.65, 0.75]), tmp_path)
    T.execute(ws, "flow_load", {})
    assert not [f for f in ws.findings.items if f.code == "flow.channels_swapped"]


def test_detector_voltage_that_differs_between_files(tmp_path):
    d = _flow_folder(tmp_path)
    rng = np.random.default_rng(7)
    import flowio
    for i, v in ((1, "500"), (2, "500"), (3, "500"), (4, "650")):
        x, _ = synth_sample(rng)
        with open(d / f"s{i}.fcs", "wb") as fh:
            flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=CHANNELS,
                              opt_channel_names=STAINS, metadata_dict={"$CYT": "test", "$P1V": v})
    ws = _load(d, tmp_path)
    T.execute(ws, "flow_load", {})
    acq = [f for f in ws.findings.items if f.code == "flow.acquisition_differs"]
    assert [(f.samples, list(f.evidence["differences"])) for f in acq] == [(["s4"], ["FL1-H voltage"])]


def test_declared_panel_that_agrees_with_the_odd_file_resolves_the_keyword_mismatch(tmp_path):
    d = _planted_like(tmp_path)
    ws = _load(d, tmp_path)
    T.execute(ws, "flow_load", {})
    assert "flow.panel_mismatch:s4" in {ws.findings.key(f) for f in ws.findings.items}
    T.execute(ws, "flow_declare_panel", {"panel": {"FL1-H": "CD19 PE", "FL2-H": "CD3 FITC", "FL3-H": "PI"}})
    verifier.verify(ws)
    keys = {ws.findings.key(f) for f in ws.findings.items if f.code == "flow.panel_mismatch"}
    assert "flow.panel_mismatch:s4" not in keys and {"flow.panel_mismatch:s1", "flow.panel_mismatch:s3"} <= keys


def test_a_name_every_file_shares_is_a_naming_note_not_a_warning_per_file(tmp_path):
    """The planted set's clean task 2: every file says 'GZB-SA' where the model's panel says 'Granzyme B'."""
    ws = _load(_flow_folder(tmp_path), tmp_path)
    T.execute(ws, "flow_load", {})
    T.execute(ws, "flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "Granzyme B", "FL3-H": "PI"}})
    verifier.verify(ws)
    got = [(f.code, f.severity, f.samples) for f in ws.findings.items if f.code.startswith("flow.panel")]
    assert got == [("flow.panel_naming", "info", [])], got


def test_byte_identical_files_of_any_type(tmp_path):
    d = tmp_path / "plates"
    d.mkdir()
    (d / "plate1.csv").write_text("A1,0.5\nA2,0.7\n")
    (d / "plate2.csv").write_text("A1,0.5\nA2,0.7\n")
    (d / "plate3.csv").write_text("A1,0.6\nA2,0.7\n")
    (d / "task.md").write_text("# plates\n")
    ws = _load(d, tmp_path)
    found = verifier.preflight(ws)
    assert [(f.code, f.samples) for f in found] == [("intake.duplicate_file", ["plate1.csv", "plate2.csv"])]
    # an assay's own duplicate finding on the same files supersedes it, and keeps its acknowledgment
    ws.findings.acknowledged["intake.duplicate_file:plate1.csv,plate2.csv"] = "plate2 not used"
    ws.findings.add(Finding("platereader.duplicate_file", "block", "same wells", ["plate1", "plate2"]))
    verifier.verify(ws)
    keys = {ws.findings.key(f) for f in ws.findings.items}
    assert "intake.duplicate_file:plate1.csv,plate2.csv" not in keys
    assert ws.findings.acknowledged["platereader.duplicate_file:plate1,plate2"] == "plate2 not used"


def test_mentioned_needs_the_sample_and_a_word_for_the_problem():
    f = Finding("flow.duplicate_file", "block", "x", ["s1", "s2"])
    assert mentioned(f, "Data quality:\n- s2 is an identical copy of s1 and was excluded.")
    assert not mentioned(f, "| s1 | 30.1 |\n| s2 | 30.1 |\nAll files were fine.")
    m = Finding("intake.missing_file", "warn", "x", [], {"files": ["FMO_CD90.fcs"]})
    assert mentioned(m, "CD90 was gated without the FMO_CD90.fcs control.")


# -------------------------------------------------- acknowledge and finish
def _ws_with_duplicate(tmp_path):
    ws = _load(_planted_like(tmp_path), tmp_path)
    ws.sheet_text = "# Flow task\n\nFour files s1-s4: describe the data quality.\n"     # no output files asked for
    T.execute(ws, "flow_load", {})
    return ws


def test_acknowledge_resolves_keys_models_get_slightly_wrong(tmp_path):
    ws = _ws_with_duplicate(tmp_path)
    ws.findings.add(Finding("scrna.no_mito_genes", "warn", "no MT- genes", []))
    out, err = T.execute(ws, "acknowledge", {"items": [
        {"key": "scrna.no_mito_genes", "handling": "no mito filter"},              # trailing ':' dropped
        {"key": "flow.duplicate_file:s2,s1", "handling": "s2 excluded"},            # samples in another order
        {"key": "flow.dead_channel", "handling": "s3 excluded"}]})                  # bare code, one finding
    assert not err, out
    assert {"scrna.no_mito_genes:", "flow.duplicate_file:s1,s2", "flow.dead_channel:s3"} <= set(ws.findings.acknowledged)
    out, err = T.execute(ws, "acknowledge", {"key": "flow.nothing_like_it", "handling": "x"})
    assert err and "no finding" in out


def test_finish_acknowledges_in_the_same_call_and_names_unmentioned_problems_once(tmp_path):
    ws = _ws_with_duplicate(tmp_path)
    acks = [{"key": ws.findings.key(f), "handling": "excluded or caveated"} for f in ws.findings.items
            if f.severity in ("warn", "block")]
    out, err = T.execute(ws, "finish", {"report": "Analysis done.", "acknowledge": acks})
    assert err and "does not mention these data problems" in out and "flow.duplicate_file:s1,s2" in out, out
    assert not ws.findings.open_items()                          # the acknowledgments were kept
    out, err = T.execute(ws, "finish", {"report": "Analysis done."})   # once only: accepted, and recorded
    assert not err, out
    assert set(ws.finished_report["data_quality_not_in_report"]) >= {"flow.duplicate_file:s1,s2",
                                                                    "flow.dead_channel:s3", "flow.panel_mismatch:s4"}


def test_finish_accepts_a_report_that_names_each_problem(tmp_path):
    ws = _ws_with_duplicate(tmp_path)
    acks = [{"key": ws.findings.key(f), "handling": "handled"} for f in ws.findings.items
            if f.severity in ("warn", "block")]
    report = ("Data quality:\n- s2 is an identical copy (duplicate) of s1: excluded.\n- s3: the PI channel is dead "
              "(no signal): excluded.\n- s4: the stain names in the file header are swapped (FL1-H/FL2-H); gated by "
              "detector as the sheet says.\n")
    out, err = T.execute(ws, "finish", {"report": report, "acknowledge": acks})
    assert not err, out
    assert ws.finished_report["data_quality_not_in_report"] == []


def test_a_bad_key_in_finish_does_not_use_up_a_finish_attempt(tmp_path):
    ws = _ws_with_duplicate(tmp_path)
    out, err = T.execute(ws, "finish", {"report": "x", "acknowledge": [{"key": "nope", "handling": "x"}]})
    assert err and "no finding" in out and ws.finish_attempts == 0


def test_one_refusal_lists_every_problem(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text("# a task\n\n1. Write `summary.csv` with columns `group,note`.\n")
    ws = _load(d, tmp_path)
    out, err = T.execute(ws, "finish", {"report": "The result was 42.7 percent."})
    assert err and "fix all 2 of these" in out and "summary.csv" in out and "citation checker" in out, out


def test_read_file_reads_an_output_the_analysis_wrote(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text("# a task\n")
    ws = _load(d, tmp_path)
    T.execute(ws, "write_values_csv", {"filename": "summary.csv", "rows": [{"group": "A", "note": "ok"}]})
    out, err = T.execute(ws, "read_file", {"name": "summary.csv"})
    assert not err and "written by this analysis" in out and "group,note" in out, out
    out, err = T.execute(ws, "read_file", {"name": "meta.json"})
    assert err


# ------------------------------------------------------------- agent loop
def _seen(messages, text):
    return any(m.get("role") == "user" and text in str(m.get("content")) for m in messages)


class LoopClient(ScriptedClient):
    """ScriptedClient that also replays replies cut off by the output limit ("TRUNCATED": no content, no tool call,
    finish_reason length) and records each request's keyword arguments."""

    def __init__(self, steps, clock=None, step_s=0.0):
        super().__init__(steps)
        self.kwargs = []
        self.clock, self.step_s = clock, step_s

    def create(self, model, messages, tools=None, **kw):
        if tools is not None:
            self.kwargs.append(kw)
            if self.clock is not None:
                self.clock.t += self.step_s
            if self.n < len(self.steps) and self.steps[self.n] == "TRUNCATED":
                self.seen.append(messages)
                self.n += 1
                msg = SimpleNamespace(content="", tool_calls=None)
                return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="length")],
                                       usage=SimpleNamespace(prompt_tokens=10, completion_tokens=16384))
        return super().create(model, messages, tools, **kw)


def _task(tmp_path, sheet="# a task\n\nSay done.\n"):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text(sheet)
    return d


def test_first_message_holds_the_preflight_findings_and_the_outputs(tmp_path):
    saw = {}

    def first(messages):
        saw["text"] = messages[1]["content"]
        return [("list_files", {})]

    meta = agent.analyze(_planted_like(tmp_path), tmp_path / "run", AgentConfig(max_turns=6, model="t"),
                         client=LoopClient([first, [("finish", {"report": "x"})]]))
    t = saw["text"]
    assert "Checks the harness ran before your first step" in t
    for k in ("flow.duplicate_file:s1,s2", "flow.dead_channel:s3", "flow.panel_mismatch:s4", "`summary.csv`"):
        assert k in t, k
    assert {"flow.duplicate_file:s1,s2", "flow.dead_channel:s3", "flow.panel_mismatch:s4"} <= set(meta["preflight"])


def test_truncated_replies_are_retried_with_thinking_off_and_do_not_end_the_run(tmp_path):
    steps = ["TRUNCATED", [("list_files", {})], "TRUNCATED", "TRUNCATED", [("list_files", {})], "TRUNCATED",
             [("finish", {"report": "Done."})]]
    client = LoopClient(steps)
    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=20, model="t"), client=client)
    assert meta["finished"], meta["reason"]
    sent_no_think = [i for i, kw in enumerate(client.kwargs) if kw.get("extra_body") == NO_THINK]
    assert sent_no_think[:2] == [1, 3], sent_no_think   # the turn after each cut-off reply (not after a no-think one)
    assert meta["loop"]["truncated"] == 4


def test_three_cut_off_replies_in_a_row_stop_only_after_the_no_think_retries(tmp_path):
    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=20, model="t"),
                         client=LoopClient(["TRUNCATED"] * 12))
    assert meta["reason"] == "no_tool_calls" and meta["turns"] == 6, meta   # v1.5 stopped at turn 3


def test_same_call_same_result_is_marked_and_a_stall_note_follows(tmp_path):
    saw = {}

    def check(messages):
        saw["same"] = any(m.get("role") == "tool" and "returned exactly this result before" in str(m.get("content"))
                          and json.loads(m["content"]).get("harness_note") for m in messages)
        saw["stall"] = _seen(messages, STALL_NOTE.split("{")[0])
        return [("finish", {"report": "Done."})]

    steps = [[("verify", {})]] * 5 + [check]
    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=20, model="t"),
                         client=LoopClient(steps))
    assert saw == {"same": True, "stall": True} and meta["finished"], (saw, meta["loop"])
    assert meta["loop"]["stall_notes"] == 1 and meta["loop"]["redundant_calls"] >= 3


def test_lookups_repeated_after_compaction_do_not_count_as_a_stall(tmp_path):
    steps = [[("list_artifacts", {})]] * 6 + [[("finish", {"report": "Done."})]]
    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=20, model="t"),
                         client=LoopClient(steps))
    assert meta["finished"] and meta["loop"]["stall_notes"] == 0


class Clock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


def test_time_budget_note_and_a_cheap_last_turn_when_time_runs_out_first(tmp_path, monkeypatch):
    """60 s per turn and a 45-minute limit: the time runs out at turn ~45 of 80, where v1.5's turn notes never fire."""
    clock = Clock()
    monkeypatch.setattr(agent, "time", SimpleNamespace(monotonic=clock.monotonic, time=_time.time))
    saw = {}

    def step(messages):
        if _seen(messages, TIME_NOTE.split(":")[0] + ":") and "time" not in saw:
            saw["time"] = len(client.kwargs)
        if _seen(messages, FINAL_NOTE.split(":")[0]):
            saw["final"] = len(client.kwargs)
            return [("finish", {"report": "Done."})]
        return [("list_files", {})]

    client = LoopClient([step] * 80, clock=clock, step_s=60.0)
    meta = agent.analyze(_task(tmp_path), tmp_path / "run",
                         AgentConfig(max_turns=80, max_wall_s=45 * 60, model="t"), client=client)
    assert meta["finished"], meta["reason"]
    assert 20 <= saw["time"] <= 30 and 40 <= saw["final"] <= 46, saw
    assert client.kwargs[saw["final"] - 1].get("extra_body") == NO_THINK     # the last turn goes without thinking
    assert meta["loop"]["final_note"] and meta["loop"]["budget_notes"][0]["by_time"] <= 20


def test_turn_bound_runs_keep_the_v15_turn_note(tmp_path):
    saw = {}

    def check(messages):
        saw["note"] = _seen(messages, "20 of 32 turns left")
        return [("finish", {"report": "Done."})]

    meta = agent.analyze(_task(tmp_path), tmp_path / "run", AgentConfig(max_turns=32, model="t"),
                         client=LoopClient([[("list_files", {})]] * 12 + [check]))
    assert saw["note"] and meta["finished"]


@pytest.mark.parametrize("ablate", [("no_verifier",)])
def test_no_preflight_under_the_no_verifier_ablation(tmp_path, ablate):
    saw = {}

    def first(messages):
        saw["text"] = messages[1]["content"]
        return [("finish", {"report": "x"})]

    agent.analyze(_planted_like(tmp_path), tmp_path / "run", AgentConfig(max_turns=5, model="t", ablate=ablate),
                  client=LoopClient([first]))
    assert "Checks the harness ran" not in saw["text"]


def test_meta_and_findings_json_carry_the_preflight(tmp_path):
    meta = agent.analyze(_planted_like(tmp_path), tmp_path / "run", AgentConfig(max_turns=4, model="t"),
                         client=LoopClient([[("finish", {"report": "x"})]]))
    saved = json.loads((tmp_path / "run" / "findings.json").read_text())
    assert {"flow.duplicate_file:s1,s2", "flow.dead_channel:s3", "flow.panel_mismatch:s4"} <= {f["key"] for f in saved}
    assert meta["loop"]["truncated"] == 0


# ------------------------------------------- findings that carry a concrete fix
def _fake_count_tool(monkeypatch):
    """A tool like ihc_positive_cells: a per-nucleus call raises a blocking finding whose evidence names the fix."""
    def fake_count(ws, objects="nuclei", name="pos", threshold="auto_batch"):
        if objects == "nuclei":
            ws.findings.add(Finding("fake.nuclei_not_cells", "block", f"{name}: nuclei are not the stained cells.",
                                    ["s1"], {"rerun_args": {"objects": "auto"}}))
        return {"population": name, "objects": objects}
    schema = {"type": "function", "function": {"name": "fake_count", "description": "count", "parameters": {
        "type": "object", "properties": {"objects": {"type": "string"}, "name": {"type": "string"},
                                         "threshold": {"type": "string"}}, "required": []}}}
    monkeypatch.setitem(T.TOOLS, "fake_count", {"fn": fake_count, "schema": schema})


def test_a_finding_with_a_rerun_is_an_action_and_its_acknowledgment_is_refused_once(tmp_path, monkeypatch):
    _fake_count_tool(monkeypatch)
    ws = _load(_task(tmp_path), tmp_path)
    ws.findings.add(Finding("other.thing", "warn", "x", ["s2"]))
    out, err = T.execute(ws, "fake_count", {"objects": "nuclei", "name": "neun_pos"})
    res = json.loads(out)
    assert not err and list(res)[0] == "harness_action"
    assert 'fake_count(objects="auto", name="neun_pos")' in res["harness_action"], res["harness_action"]
    out, _ = T.execute(ws, "verify", {})
    act = {f["key"]: f.get("action") for f in json.loads(out)["open_findings"]}
    assert "re-run fake_count" in act["fake.nuclei_not_cells:s1"] and act["other.thing:s2"] is None
    out, err = T.execute(ws, "acknowledge", {"items": [{"key": "fake.nuclei_not_cells:s1", "handling": "noted"},
                                                       {"key": "other.thing:s2", "handling": "caveat"}]})
    assert err and "concrete fix" in out and "Recorded: other.thing:s2" in out, out
    assert "other.thing:s2" in ws.findings.acknowledged and "fake.nuclei_not_cells:s1" not in ws.findings.acknowledged
    out, err = T.execute(ws, "acknowledge", {"key": "fake.nuclei_not_cells:s1",
                                             "handling": "per-nucleus is right: the marker is nuclear"})
    assert not err and ws.findings.acknowledged["fake.nuclei_not_cells:s1"].startswith("per-nucleus")


def test_making_the_suggested_call_resolves_the_finding(tmp_path, monkeypatch):
    _fake_count_tool(monkeypatch)
    ws = _load(_task(tmp_path), tmp_path)
    T.execute(ws, "fake_count", {"objects": "nuclei", "name": "neun_pos"})
    out, err = T.execute(ws, "fake_count", {"objects": "auto", "name": "neun_pos"})
    assert not err and "resolved by this call: fake.nuclei_not_cells:s1" in json.loads(out)["harness_action"]
    assert ws.findings.acknowledged["fake.nuclei_not_cells:s1"].startswith("resolved:")
    assert verifier.readiness(ws)["ready"]


def test_finish_acknowledge_of_a_pending_rerun_is_refused_without_using_an_attempt(tmp_path, monkeypatch):
    _fake_count_tool(monkeypatch)
    ws = _load(_task(tmp_path), tmp_path)
    T.execute(ws, "fake_count", {"objects": "nuclei"})
    out, err = T.execute(ws, "finish", {"report": "Done.", "acknowledge": [{"key": "fake.nuclei_not_cells:s1",
                                                                            "handling": "noted"}]})
    assert err and "concrete fix" in out and ws.finish_attempts == 0, out


def test_the_ihc_nuclei_not_cells_finding_asks_for_the_rerun_and_the_rerun_resolves_it(tmp_path):
    """The SEA-AD fix (ihc.nuclei_not_cells, evidence rerun_args {"objects": "auto"}) on test_ihc_marker's soma tiles."""
    import benchanalyst.tools_ihc  # noqa: F401
    from test_ihc_marker import write_set
    d = tmp_path / "soma"
    write_set(d, np.random.default_rng(7), 1.0)
    (d / "task.md").write_text("# NeuN density\n")
    ws = _load(d, tmp_path)
    for name, args in (("ihc_load", {"pixel_size_um": 0.5}), ("ihc_segment", {"channel": "hematoxylin"})):
        out, err = T.execute(ws, name, args)
        assert not err, out
    out, err = T.execute(ws, "ihc_positive_cells", {"marker_channel": "DAB", "threshold": "auto_batch",
                                                   "objects": "nuclei", "name": "neun_pos"})
    res = json.loads(out)
    assert not err and "ihc.nuclei_not_cells" in res["harness_action"] and '"objects": "auto"' in res["harness_action"]
    key = next(iter(ws.reruns))
    out, err = T.execute(ws, "acknowledge", {"key": key, "handling": "noted"})
    assert err and "re-run ihc_positive_cells" in out
    out, err = T.execute(ws, "ihc_positive_cells", {"marker_channel": "DAB", "threshold": "auto_batch",
                                                   "objects": "auto", "name": "neun_pos"})
    assert not err and ws.reruns[key]["done"] and ws.findings.acknowledged[key].startswith("resolved:")
