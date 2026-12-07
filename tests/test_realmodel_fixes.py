"""Fixes from the first real-model runs of the new assays (eval/results/2026-11-25-newassays-realmodel)."""

import json

from benchanalyst import tools as T
from benchanalyst.synth_flow_comp import LYMPH_POLYGON, make_comp_dataset


def test_shape_sent_as_json_text_is_read(tmp_path):
    make_comp_dataset(tmp_path / "data", seed=3)
    ws = T.Workspace(tmp_path / "data", tmp_path / "run")
    T.execute(ws, "flow_load", {})
    txt, err = T.execute(ws, "flow_gate_2d", {"name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A",
                                               "polygon": json.dumps(LYMPH_POLYGON)})
    assert not err, txt
    assert "_json_arg" not in T.TOOLS and "_decode_json_args" not in T.TOOLS


def test_a_bug_inside_a_tool_fails_the_call_not_the_run(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    ws = T.Workspace(tmp_path / "data", tmp_path / "run")

    def broken(ws):
        return [].values()
    monkeypatch.setitem(T.TOOLS, "broken_tool", {"fn": broken, "schema": T.TOOLS["list_files"]["schema"]})
    txt, err = T.execute(ws, "broken_tool", {})
    assert err and "AttributeError" in txt and "failed inside the tool" in txt


def test_interactive_finish_asks_for_the_assay_review_once(tmp_path):
    """A real-model run with someone following skipped review_plate; finish now asks for it once (batch runs never)."""
    from benchanalyst import agent, synth_platereader as synth
    from benchanalyst.agent import AgentConfig
    from conftest import ScriptedClient
    from test_adjust import _plate_steps
    task = tmp_path / "plates"
    synth.make_task(task, seed=1, parts=("viability",))
    meta = agent.analyze(task, tmp_path / "run", AgentConfig(max_turns=14, interactive=True),
                         client=ScriptedClient(_plate_steps()), review_handler=lambda r: {"decision": "approve"})
    tr = (tmp_path / "run" / "trajectory.jsonl").read_text()
    assert meta["finished"] and tr.count("a scientist is following this analysis: call review_plate") == 1
    meta2 = agent.analyze(task, tmp_path / "batch", AgentConfig(max_turns=14), client=ScriptedClient(_plate_steps()))
    assert meta2["finished"] and "a scientist is following" not in (tmp_path / "batch" / "trajectory.jsonl").read_text()


def test_reporter_pairs_each_condition_over_its_own_control(tmp_path):
    """Stop-codon readthrough (public dual-luciferase data): each test construct over its own control construct."""
    import pandas as pd
    import pytest
    from benchanalyst import synth_platereader as synth
    from benchanalyst.synth_platereader import LUC_CONDITIONS
    synth.make_task(tmp_path / "plates", seed=2, parts=("luciferase",))
    ws = T.Workspace(tmp_path / "plates", tmp_path / "run")
    txt, err = T.execute(ws, "plate_load", {"reads": {"firefly": "luciferase.csv#1", "renilla": "luciferase.csv#2"},
                                            "layout_file": "luciferase_layout.csv", "name": "luc", "readout": "luminescence"})
    assert not err, txt
    txt, err = T.execute(ws, "plate_reporter", {"plate": "luc", "read": "firefly", "normalizer": "renilla",
                                                "pairs": {"TNF_10ng+inhibitor": "TNF_10ng", "TNF_1ng": "TNF_10ng"}})
    assert not err, txt
    pct = ws.store.get("plate/luc/TNF_10ng+inhibitor/pair_pct").value
    want = 100 * LUC_CONDITIONS["TNF_10ng+inhibitor"] / LUC_CONDITIONS["TNF_10ng"]
    assert pct == pytest.approx(want, rel=0.12)
    txt, err = T.execute(ws, "plate_write_table", {"filename": "readthrough.csv", "what": "readthrough",
                                                   "columns": ["construct", "control", "readthrough_pct"]})
    assert not err, txt
    df = pd.read_csv(tmp_path / "run" / "readthrough.csv")
    assert list(df.columns) == ["construct", "control", "readthrough_pct"] and len(df) == 2
    # the "A=B" form pairs by a token in the names
    txt, err = T.execute(ws, "plate_reporter", {"plate": "luc", "read": "firefly", "normalizer": "renilla",
                                                "pairs": "1ng=10ng"})
    assert not err and "TNF_1ng" in txt, txt


def test_image_dose_response_recovers_the_ec50(tmp_path):
    """BBBC013 runs could not fit the EC50 of an image readout (no tool did); ihc_dose_response does."""
    import pytest
    from benchanalyst.synth_transloc import EC50, make_plate
    truth = make_plate(tmp_path / "plate", seed=2, p_express=1.0).set_index("image")
    ws = T.Workspace(tmp_path / "plate", tmp_path / "run")
    for name, args in (("ihc_load", {}), ("ihc_segment", {"channel": "DAPI"}), ("ihc_translocation", {"channel": "GFP"})):
        txt, err = T.execute(ws, name, args)
        assert not err, (name, txt)
    doses = {n.split("_")[0]: float(r.dose) for n, r in truth.iterrows() if r.role == "dose"}
    txt, err = T.execute(ws, "ihc_dose_response", {"readout": "translocation", "doses": doses})
    assert not err, txt
    ec50 = ws.store.get("ihc/dose_response/gfp_nuc_cyto_ratio/ec50").value
    assert ec50 == pytest.approx(EC50, rel=0.5)


def test_write_values_csv_takes_stored_values_only(tmp_path):
    (tmp_path / "data").mkdir()
    ws = T.Workspace(tmp_path / "data", tmp_path / "run")
    ws.store.number("qpcr/MT7/group/treatment/p", 3e-5, "", "p")
    ws.store.number("qpcr/MT7/group/treatment/ddct", -0.6848, "", "ddct")
    txt, err = T.execute(ws, "write_values_csv", {"filename": "ddct.csv", "rows": [
        {"comparison": "treatment vs control", "ddct": "[[qpcr/MT7/group/treatment/ddct]]", "p": "qpcr/MT7/group/treatment/p"}]})
    assert not err, txt
    assert (tmp_path / "run" / "ddct.csv").read_text().splitlines()[1].startswith("treatment vs control,-0.6848")
    txt, err = T.execute(ws, "write_values_csv", {"filename": "x.csv", "rows": [{"ddct": -0.68}]})
    assert err and "stored results" in txt
    txt, err = T.execute(ws, "write_values_csv", {"filename": "x.csv", "rows": [{"ddct": "[[nope/x]]"}]})
    assert err and "no stored" in txt
