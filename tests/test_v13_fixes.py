"""v1.3 fixes found on the held-out v1.2 runs: (1) the history is compacted by the size of the prompt about to be sent,
so one turn of large tool results cannot overrun the server's window, and a context overflow is retried once with a
shorter history; (2) the output check has its own refusal budget and says how to rename misnamed columns."""

import json


from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig, cap_result, compact, estimate_prompt, message_chars
from benchanalyst.outputs_check import suggest_columns
from conftest import ScriptedClient

SHEET = "# NeuN task\n\n1. Count NeuN+ cells per layer.\n2. Write `summary.csv` with columns `layer,neun_pos_per_mm2`.\n"
WRONG = ("sample,n_images,neun_pos_density_per_mm2,neun_pos_density_per_mm2_sd\n"
         "Layer1,4,110.0,5.0\nLayer2,4,330.0,9.0\n")


def _history(big_chars):
    msgs = [{"role": "system", "content": "s" * 4000}, {"role": "user", "content": "u" * 2000}]
    for i in range(12):
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "t", "arguments": "{}"}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "r" * 3000})
    msgs.append({"role": "assistant", "content": "", "tool_calls": [
        {"id": "cbig", "type": "function", "function": {"name": "t", "arguments": "{}"}}]})
    msgs.append({"role": "tool", "tool_call_id": "cbig", "content": "x" * big_chars})
    return msgs


def test_compaction_uses_the_prompt_about_to_be_sent():
    cfg = AgentConfig(context_tokens=65536)
    msgs = _history(240_000)
    # the last prompt was small (before the big result): v1.2 would not compact at all
    last_prompt, last_chars = 14_000, message_chars(msgs[:-2])
    assert last_prompt < 0.55 * cfg.context_tokens
    assert estimate_prompt(msgs, last_prompt, last_chars) > cfg.context_tokens
    out = compact(msgs, cfg, last_prompt, last_chars)
    ratio = last_prompt / last_chars
    assert message_chars(out) * ratio <= cfg.context_tokens - 3072
    assert out[-1]["content"].startswith("x") and "cut at" in out[-1]["content"]     # the newest result is cut, kept
    assert out[0] == msgs[0] and out[1] == msgs[1]                                    # system and sheet untouched


def test_small_history_is_left_alone():
    cfg = AgentConfig(context_tokens=65536)
    msgs = _history(1000)
    assert compact(msgs, cfg, 9000, message_chars(msgs)) == msgs


def test_single_results_are_capped():
    cfg = AgentConfig(max_result_chars=1000)
    r = cap_result("y" * 5000, cfg)
    assert len(r) < 1300 and "cut at 1000 of 5000" in r
    assert cap_result("short", cfg) == "short"


class Overflow(ScriptedClient):
    """The server refuses the first request as too long, then answers normally."""

    def __init__(self, steps):
        super().__init__(steps)
        self.refused = 0
        self.sizes = []

    def create(self, model, messages, tools=None, **kw):
        if tools is not None:
            self.sizes.append(message_chars(messages))
            if not self.refused:
                self.refused = 1
                raise RuntimeError("Error code: 400 - This model's maximum context length is 131072 tokens. However, "
                                   "you requested 16384 output tokens and your prompt contains at least 114689 input "
                                   "tokens")
        return super().create(model, messages, tools=tools, **kw)


def test_a_context_overflow_is_retried_with_a_shorter_history(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text("# a task\n\nSay done.\n")
    c = Overflow([[("finish", {"report": "Done."})]])
    meta = agent.analyze(d, tmp_path / "run", AgentConfig(max_turns=3, model="t"), client=c)
    assert meta["finished"], meta
    events = [json.loads(x) for x in (tmp_path / "run" / "trajectory.jsonl").read_text().splitlines()]
    assert any(e.get("event") == "context_retry" for e in events)


def test_column_suggestions_map_misnamed_columns(tmp_path):
    p = tmp_path / "summary.csv"
    p.write_text(WRONG)
    assert suggest_columns(p, ["layer", "neun_pos_per_mm2"]) == {"layer": "sample",
                                                                 "neun_pos_per_mm2": "neun_pos_density_per_mm2"}


def test_output_check_has_its_own_budget_and_a_fix_hint(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text(SHEET)
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = SHEET
    (ws.out_dir / "summary.csv").write_text(WRONG)
    errs = []
    for _ in range(T.OUTPUT_REFUSALS):
        text, err = T.execute(ws, "finish", {"report": "Done."})
        assert err, text
        errs.append(text)
    assert ws.finish_attempts >= 3                 # v1.2 accepted from the third finish on; v1.3 still refuses
    assert '"layer": "sample"' in errs[0] and '"neun_pos_per_mm2": "neun_pos_density_per_mm2"' in errs[0]
    text, err = T.execute(ws, "finish", {"report": "Done."})
    assert not err, text
    assert json.loads(text)["output_problems_at_finish"][0]["file"] == "summary.csv"


def test_fixed_columns_are_accepted(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "task.md").write_text(SHEET)
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = SHEET
    (ws.out_dir / "summary.csv").write_text("layer,neun_pos_per_mm2\nLayer1,110.0\n")
    text, err = T.execute(ws, "finish", {"report": "Done."})
    assert not err, text
    assert json.loads(text)["output_problems_at_finish"] == []




# ---- v1.3.1: scRNA tables could not be renamed, so the sheet's donor_id was impossible (dev check, 2026-11-27)
class _FakeScrna:
    def table(self, what, result=None, format="long"):
        import pandas as pd
        return pd.DataFrame({"sample": ["D1", "D1", "D2"], "cell_type": ["T", "B", "T"], "n_cells": [5, 3, 4],
                             "pct_of_cells": [62.5, 37.5, 100.0]})


SC_SHEET = ("# scRNA task\n\n1. Annotate cell types. Write `cell_labels.csv` with columns `cell_id,cell_type`.\n"
            "2. Write `proportions.csv` with columns `donor_id,cell_type,pct_of_cells`.\n")


def test_scrna_write_table_renames_columns(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    ws = T.Workspace(d, tmp_path / "run")
    ws.assays["scrna"] = _FakeScrna()
    text, err = T.execute(ws, "scrna_write_table", {"filename": "proportions.csv", "what": "proportions",
                                                    "columns": {"donor_id": "sample", "cell_type": "cell_type",
                                                                "pct_of_cells": "pct_of_cells"}})
    assert not err, text
    assert (ws.out_dir / "proportions.csv").read_text().splitlines()[0] == "donor_id,cell_type,pct_of_cells"
    text, err = T.execute(ws, "scrna_write_table", {"filename": "p2.csv", "what": "proportions",
                                                    "columns": '{"donor_id": "nope"}'})
    assert err and "unknown fields" in text and "sample" in text   # the shared tablecols error names the fields


def test_hint_maps_donor_id_to_sample(tmp_path):
    p = tmp_path / "proportions.csv"
    p.write_text("sample,cell_type,n_cells,pct_of_cells\nD1,T,5,62.5\n")
    assert suggest_columns(p, ["donor_id"]) == {"donor_id": "sample"}


def test_no_known_fix_keeps_two_refusals(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    sheet = "# task\n\n1. Write `out.csv` with columns `alpha,beta`.\n"
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = sheet
    (ws.out_dir / "out.csv").write_text("x,y\n1,2\n")
    assert T.execute(ws, "finish", {"report": "Done."})[1]
    assert T.execute(ws, "finish", {"report": "Done."})[1]
    text, err = T.execute(ws, "finish", {"report": "Done."})
    assert not err, text                         # nothing to suggest: accepted at the third finish, as in v1.2
