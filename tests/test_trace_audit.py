"""Data-point tracing (trace.py) and the run audit (audit.py): the ledger's hash chain, the input manifest, output
cells traced to stored results, and a model-free replay that labels each output value verified or mismatch."""

import json

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent, audit, cli, trace
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from conftest import ScriptedClient


def _ack_all(messages):
    res = json.loads(messages[-1]["content"])
    return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
            for f in res["open_findings"]] or [("list_artifacts", {"prefix": "elisa/plate/fit"})]


@pytest.fixture(scope="module")
def elisa_run(tmp_path_factory):
    """A scripted (model-free) ELISA analysis on a synthetic plate, finished through the real harness."""
    from benchanalyst.synth_elisa import make_plate
    base = tmp_path_factory.mktemp("elisa")
    task = base / "plate"
    make_plate(task, seed=3, dilution=2)
    steps = [
        [("read_file", {"name": "task.md"})],
        [("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv",
                            "standards_file": "standards.csv", "dilution": 2, "name": "plate"})],
        [("write_elisa_csv", {"filename": "concentrations.csv", "plate": "plate",
                              "columns": ["sample", {"conc_ng_ml": "conc|div:1000|round:4"}, "status"]})],
        [("verify", {})],
        _ack_all,
        [("finish", {"report": "The 4PL fit had R^2 [[elisa/plate/fit/r2]]; the quantifiable range is "
                               "[[elisa/plate/lloq]] to [[elisa/plate/uloq]]."})],
    ]
    out = base / "run"
    meta = agent.analyze(task, out, AgentConfig(max_turns=12), client=ScriptedClient(steps))
    assert meta["finished"], meta
    return task, out


def _copy_run(src, dst):
    import shutil
    shutil.copytree(src, dst)
    return dst


# --------------------------------------------------------------------- ledger
def test_ledger_chain_and_edited_artifacts_json(tmp_path):
    st = ArtifactStore(tmp_path)
    st.number("a/x", 1.25, provenance={"tool": "t"})
    st.number("a/y", 2.5)
    st.table("a/t", pd.DataFrame({"v": [1.0, 2.0]}))
    st.number("a/x", 1.5)                          # an overwrite is a new entry
    led = trace.check_ledger(tmp_path)
    assert led["present"] and led["entries"] == 4 and not led["broken"] and not led["edited"]
    assert [json.loads(x)["id"] for x in (tmp_path / "ledger.jsonl").read_text().splitlines()][-1] == "a/x"

    # a value changed in artifacts.json after it was computed
    data = json.loads((tmp_path / "artifacts.json").read_text())
    next(d for d in data if d["id"] == "a/y")["value"] = 3.0
    (tmp_path / "artifacts.json").write_text(json.dumps(data))
    led = trace.check_ledger(tmp_path)
    assert [e["id"] for e in led["edited"]] == ["a/y"]

    # a stored table file changed
    p = tmp_path / ArtifactStore.load(tmp_path).get("a/t").path
    p.write_text("v\n1.0\n9.0\n")
    assert {e["id"] for e in trace.check_ledger(tmp_path)["edited"]} == {"a/y", "a/t"}

    # a ledger line edited to hide it: the chain breaks
    lines = (tmp_path / "ledger.jsonl").read_text().splitlines()
    e = json.loads(lines[1])
    e["value"] = 3.0
    lines[1] = json.dumps(e)
    (tmp_path / "ledger.jsonl").write_text("\n".join(lines) + "\n")
    assert trace.check_ledger(tmp_path)["broken"]


def test_old_run_without_ledger_loads_and_audit_says_so(tmp_path):
    (tmp_path / "artifacts.json").write_text(json.dumps([{"id": "a/x", "kind": "number", "value": 1.0, "unit": "",
                                                          "label": "", "path": "", "provenance": {}}]))
    assert ArtifactStore.load(tmp_path).get("a/x").value == 1.0
    assert trace.check_ledger(tmp_path) == {"present": False}
    res = audit.audit(tmp_path, write=False)
    assert res["verdict"] == "REVIEW"
    assert any("no ledger" in r["text"] for r in res["reasons"])


# --------------------------------------------------------------------- inputs
def test_input_manifest_detects_changed_removed_and_added_files(tmp_path):
    data, out = tmp_path / "data", tmp_path / "run"
    data.mkdir()
    (data / "a.csv").write_text("x\n1\n")
    (data / "b.csv").write_text("x\n2\n")
    man = trace.write_input_manifest(data, out)
    assert {f["path"] for f in man["files"]} == {"a.csv", "b.csv"} and len(man["files"][0]["sha256"]) == 64
    assert trace.input_findings(out, data) == []
    (data / "a.csv").write_text("x\n7\n")
    (data / "b.csv").unlink()
    (data / "c.csv").write_text("x\n3\n")
    found = {f.code: f for f in trace.input_findings(out, data)}
    assert found["trace.input_modified"].severity == "block"
    assert set(found["trace.input_modified"].evidence["changed"]) == {"a.csv"}
    assert found["trace.input_modified"].evidence["removed"] == ["b.csv"]
    assert found["trace.input_added"].severity == "warn" and found["trace.input_added"].samples == ["c.csv"]


def test_verify_raises_input_change_in_a_workspace(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "values.csv").write_text("x\n1\n")
    ws = T.Workspace(data, tmp_path / "run")
    trace.write_input_manifest(ws.data_dir, ws.out_dir)
    (data / "values.csv").write_text("x\n2\n")
    T.execute(ws, "verify", {})
    assert "trace.input_modified" in {f.code for f in ws.findings.items}


# -------------------------------------------------------------------- tracing
def _ws(tmp_path, sheet=""):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "sheet.md").write_text(sheet or "Write summary.csv.\n")
    ws = T.Workspace(data, tmp_path / "run")
    ws.sheet_text = sheet
    return ws


def test_write_log_and_transforms_trace(tmp_path):
    ws = _ws(tmp_path)
    ws.store.number("res/a/frac", 0.123456, provenance={"tool": "x"})
    ws.store.number("res/b/frac", 0.5)
    txt, err = T.execute(ws, "write_values_csv", {
        "filename": "summary.csv",
        "rows": [{"group": "a", "x": "[[res/a/frac]]"}, {"group": "b", "x": "[[res/b/frac]]"}],
        "columns": ["group", {"pct": "x|mul:100|round:1"}]})
    assert not err, txt
    w = [json.loads(x) for x in (ws.out_dir / "writes.jsonl").read_text().splitlines()]
    assert w[-1]["tool"] == "write_values_csv" and w[-1]["files"][0]["name"] == "summary.csv"
    assert w[-1]["files"][0]["rows"] == 2 and w[-1]["files"][0]["columns"] == ["group", "pct"]
    tr = trace.trace_outputs(ws.out_dir)
    f = tr["files"]["summary.csv"]
    assert f["counts"]["traced"] == 2 and f["counts"]["untraced"] == 0, f
    assert f["columns"]["pct"]["transforms"] == ["mul:100", "round:1"]
    assert (ws.out_dir / "trace.json").exists()
    # the ledger names the tool call even when the provenance does not
    ws.store.number("res/c", 1.0)
    led = [json.loads(x) for x in (ws.out_dir / "ledger.jsonl").read_text().splitlines()]
    assert led[0]["tool"] == "x" and led[-1]["tool"] == ""


def test_trace_table_classes():
    pools = {"numbers": trace.Pool(), "tables": trace.Pool(), "custom": trace.Pool(), "inputs": trace.Pool(),
             "by_col": {}}
    pools["numbers"].add([0.0123456, 42.0], "stat/x")
    pools["custom"].add([7.77], "custom/s/v")
    pools["inputs"].add([250.0], "input:layout.csv")
    for p in (pools["numbers"], pools["custom"], pools["inputs"]):
        p.build()
    df = pd.DataFrame({"lane": ["1", "2", "3", "4"], "pct": ["1.23", "1.2", "4.56", "1.23"],
                       "value": ["42", "7.77", "250", "13.1"], "group": ["const", "const", "const", "const"]})
    spec = {"pct": ("x", [("mul", "100"), ("round", "2")]), "group": (None, [("const", "9.5")])}
    res = trace.trace_table(df, pools, spec, sheet_numbers=set(), tool="write_values_csv", keep_cells=True)
    c = res["columns"]
    assert c["lane"]["label"] == 4
    assert c["pct"].get("traced") == 3 and c["pct"].get("untraced") == 1     # 4.56 matches nothing
    assert c["value"]["traced"] == 1 and c["value"]["traced_custom"] == 1 and c["value"]["input"] == 1
    assert c["value"]["untraced"] == 1
    assert {u["value"] for u in res["untraced"]} == {"4.56", "13.1"}
    # a numeric const:X typed in the writer call is untraced unless the sheet names it
    df2 = pd.DataFrame({"conc": ["9.5", "9.5"]})
    r2 = trace.trace_table(df2, pools, {"conc": (None, [("const", "9.5")])}, set(), "write_elisa_csv")
    assert r2["counts"]["untraced"] == 2 and "const:9.5" in r2["untraced"][0]["reason"]
    r3 = trace.trace_table(df2, pools, {"conc": (None, [("const", "9.5")])}, {9.5}, "write_elisa_csv")
    assert r3["counts"]["label"] == 2
    # an assay write tool's own computed values: computed when the file is unchanged, untraced otherwise
    df3 = pd.DataFrame({"dff": ["0.5", "0.25"]})
    assert trace.trace_table(df3, pools, {}, set(), "calcium_write_table", computed_ok=True)["counts"]["computed"] == 2
    assert trace.trace_table(df3, pools, {}, set(), "calcium_write_table")["counts"]["untraced"] == 2


def test_custom_only_values_are_traced_custom(tmp_path):
    ws = _ws(tmp_path)
    ws.store.table("custom/step1/table", pd.DataFrame({"sample": ["s1", "s2"], "score": [0.731, 1.912]}),
                   provenance={"tool": "custom_step"})
    txt, err = T.execute(ws, "write_stored_table", {"filename": "scores.csv", "table": "custom/step1/table"})
    assert not err, txt
    tr = trace.trace_outputs(ws.out_dir)
    assert tr["files"]["scores.csv"]["counts"]["traced_custom"] == 2
    assert tr["files"]["scores.csv"]["counts"]["untraced"] == 0


def test_finish_refuses_an_edited_output_once_and_reports_provenance(tmp_path):
    ws = _ws(tmp_path)
    ws.store.number("res/a/frac", 0.25)
    T.execute(ws, "write_values_csv", {"filename": "summary.csv", "rows": [{"group": "a", "x": "[[res/a/frac]]"}]})
    p = ws.out_dir / "summary.csv"
    p.write_text(p.read_text() + "b,0.731\n")          # a typed number smuggled into the file after it was written
    txt, err = T.execute(ws, "finish", {"report": "The fraction was [[res/a/frac]]."})
    assert err and "row 2 column x = 0.731" in txt and "changed after they were written" in txt
    txt, err = T.execute(ws, "finish", {"report": "The fraction was [[res/a/frac]]."})
    assert not err, txt
    rep = (ws.out_dir / "report.md").read_text()
    assert "## Data provenance" in rep and "x=0.731" in rep and "Changed after they were written: summary.csv" in rep
    assert (ws.out_dir / "report_source.md").read_text() == "The fraction was [[res/a/frac]]."
    assert (ws.out_dir / "inputs.json").exists()          # written at finish for analyses not started by the agent
    res = audit.audit(ws.out_dir, write=False)
    assert res["verdict"] == "FAIL"
    assert {r["check"] for r in res["reasons"] if r["level"] == "FAIL"} >= {"outputs", "trace"}


# ---------------------------------------------------------------------- audit
def test_finished_run_passes_audit_with_replay(elisa_run, tmp_path):
    task, out = elisa_run
    run = _copy_run(out, tmp_path / "run")
    for name in ("inputs.json", "ledger.jsonl", "writes.jsonl", "trace.json", "report_source.md"):
        assert (run / name).exists(), name
    rep = (run / "report.md").read_text()
    assert "## Data provenance" in rep and "bioanalyst audit" in rep
    tr = json.loads((run / "trace.json").read_text())
    f = tr["files"]["concentrations.csv"]
    assert f["counts"]["traced"] > 5 and f["counts"]["untraced"] == 0
    assert f["columns"]["conc_ng_ml"]["transforms"] == ["div:1000", "round:4"]

    res = audit.audit(run, task, replay=True, timeout=600)
    assert res["verdict"] == "PASS", res["reasons"]
    assert res["replay"]["ok"] and res["replay"]["artifacts"]["mismatch"] == 0
    counts = res["cells"]["concentrations.csv"]["counts"]
    assert counts.get("verified", 0) == f["counts"]["traced"] and "mismatch" not in counts
    assert (run / "AUDIT.md").read_text().startswith("# Audit: PASS")
    assert cli.main(["audit", str(run), "--data", str(task)]) == 0


def test_smuggled_number_in_output_fails_audit(elisa_run, tmp_path):
    task, out = elisa_run
    run = _copy_run(out, tmp_path / "run")
    df = pd.read_csv(run / "concentrations.csv")
    i = df.index[df.status == "ok"][0]
    df.loc[i, "conc_ng_ml"] = 12.3456
    df.to_csv(run / "concentrations.csv", index=False)
    res = audit.audit(run, task)
    assert res["verdict"] == "FAIL"
    fails = {r["check"]: r["text"] for r in res["reasons"] if r["level"] == "FAIL"}
    assert "concentrations.csv" in fails["outputs"] and "12.3456" in fails["trace"]
    assert cli.main(["audit", str(run), "--data", str(task)]) == 2


def test_changed_input_and_edited_report_fail_audit(elisa_run, tmp_path):
    task, out = elisa_run
    data = _copy_run(task, tmp_path / "data")
    run = _copy_run(out, tmp_path / "run")
    (data / "plate.csv").write_text((data / "plate.csv").read_text().replace("0.", "0.9", 1))
    rep = (run / "report.md").read_text()
    (run / "report.md").write_text(rep.replace("The 4PL fit had", "The 4PL fit (n = 48 wells, 0.91 accuracy) had"))
    res = audit.audit(run, data)
    fails = [r for r in res["reasons"] if r["level"] == "FAIL"]
    assert res["verdict"] == "FAIL"
    assert any(r["check"] == "inputs" and "plate.csv changed" in r["text"] for r in fails)
    assert any(r["check"] == "report" and "differs from its source" in r["text"] for r in fails)


def test_tampered_artifact_gives_replay_mismatch(elisa_run, tmp_path):
    task, out = elisa_run
    run = _copy_run(out, tmp_path / "run")
    # change one sample's stored concentration and the output file to match it: the trace still finds the value, but
    # the ledger, the write log and the replay do not
    store = ArtifactStore.load(run)
    tpath = run / store.get("elisa/plate/samples").path
    t = pd.read_csv(tpath)
    j = t.index[t.status == "ok"][0]
    sample, fake = t.loc[j, "sample"], float(t.loc[j, "conc"]) * 1.37
    t.loc[j, "conc"] = fake
    t.to_csv(tpath, index=False)
    o = pd.read_csv(run / "concentrations.csv")
    o.loc[o["sample"] == sample, "conc_ng_ml"] = round(fake / 1000, 4)
    o.to_csv(run / "concentrations.csv", index=False)
    res = audit.audit(run, task, replay=True, timeout=600)
    assert res["verdict"] == "FAIL"
    checks = {r["check"] for r in res["reasons"] if r["level"] == "FAIL"}
    assert {"ledger", "outputs", "replay"} <= checks
    cells = res["cells"]["concentrations.csv"]
    assert cells["counts"].get("mismatch") == 1 and cells["mismatch"][0]["source"] == "elisa/plate/samples"
    assert cells["counts"].get("verified", 0) > 0
    assert res["replay"]["artifacts"]["mismatch"] >= 1


def test_pool_matches_at_written_precision():
    p = trace.Pool()
    p.add([12.3449, 0.000123456, 1500.2], "x")
    p.build()
    texts = pd.Series(["12.34", "12.345", "1.23e-04", "1500", "1.3"])
    v = pd.to_numeric(texts).to_numpy(dtype=float)
    tol = trace._tolerance(texts, v)
    hit, src = p.match(v - tol, v + tol)
    assert hit.tolist() == [True, True, True, True, False]
    assert src[0] == "x" and src[4] is None
    assert np.isclose(tol[2], 0.5e-6)


def test_stored_number_as_transform_constant_traces(tmp_path):
    st = ArtifactStore(tmp_path)
    st.number("res/total", 250.0)
    pools = trace.build_pools(tmp_path, store=st)
    pools["numbers"].add([0.4], "res/frac")
    pools["numbers"].build()
    df = pd.DataFrame({"amount": ["100", "33"]})
    res = trace.trace_table(df, pools, {"amount": ("frac", [("mul", "[[res/total]]")])}, set(), "write_values_csv")
    assert res["columns"]["amount"]["traced"] == 1 and res["columns"]["amount"]["untraced"] == 1


def test_audit_lists_numbers_the_model_chose(tmp_path):
    """Settings typed into successful tool calls (gate shapes, cuts) are listed for the scientist; numbers the sheet
    names, failed calls and identifier-like keys are not."""
    import json as _json

    from benchanalyst import audit as A
    calls = [
        ("flow_gate_2d", {"name": "cells", "polygon": [[20000, 4000], [200000, 4000], [200000, 120000]]}, False),
        ("flow_gate", {"name": "live", "rules": [{"channel": "DAPI-A", "op": "<", "threshold": 3}]}, False),
        ("flow_gate", {"name": "x", "rules": [{"channel": "APC-A", "op": ">", "threshold": 7.5}]}, True),
        ("elisa_analyze", {"plate_file": "p.csv", "dilution": 50, "lane": 4}, False),
    ]
    lines = [{"event": "start"}]
    for i, (name, args, err) in enumerate(calls, 1):
        lines.append({"event": "assistant", "turn": i,
                      "tool_calls": [{"function": {"name": name, "arguments": _json.dumps(args)}}]})
        lines.append({"event": "tool", "turn": i, "name": name, "is_error": err})
    (tmp_path / "trajectory.jsonl").write_text("\n".join(_json.dumps(x) for x in lines))
    got = A.chosen_numbers(tmp_path, sheet_text="Samples were diluted 1:50.")
    pairs = {(c["tool"], c["arg"]) for c in got}
    assert ("flow_gate_2d", "polygon") in pairs                       # one row for the whole shape
    assert ("flow_gate", "rules[0].threshold") in pairs
    assert not any(c["value"] == 7.5 for c in got)                    # a failed call
    assert not any(c["arg"] == "dilution" for c in got)               # the sheet names 50
    assert not any(c["arg"] == "lane" for c in got)                   # an identifier


def test_small_numbers_count_as_named_only_as_ratios_or_with_units():
    from benchanalyst.audit import _small_named
    t = "Every unknown was run at a 1:10 dilution, treated for 3 days with 5 uM drug."
    assert _small_named(t, 10) and _small_named(t, 3) and _small_named(t, 5)
    assert not _small_named("cluster with k=3", 3)
