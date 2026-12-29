"""Round-4 group A (eval/RECENT-PAPERS-EVAL.md, round-3 next plan 1, 6, 7): value maps in the table writers
(tablecols |map, write_values_csv columns, survival relabels), the Claude CLI provider telling the model that a natively
called tool exists and ran, and plate maps whose standards are labelled s1..sN. Small synthetic data only."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from benchanalyst import providers as P
from benchanalyst import tools as T
from benchanalyst.assays.platereader import PlateError, PlateSession, read_layout
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.tablecols import ColumnError, select_columns


# ------------------------------------------------------------------ 1. value maps
def test_map_relabels_values_and_keeps_unmapped():
    df = pd.DataFrame({"dataset": ["full_set", "sub", "FULL_SET", None],
                       "group": ["drug + standard care", "standard care", "other", "x"],
                       "dose": [1.0, 2.0, 3.0, 4.0]})
    out = select_columns(df, [], [{"population": "dataset|map:full_set=all"},
                                  {"arm": "group|map:drug + standard care=drug; standard care = control"},
                                  {"d": "dose|map:1=low;2=mid"}, "group|upper|map:OTHER=misc"])
    assert out["population"].tolist()[:3] == ["all", "sub", "all"] and pd.isna(out["population"].iloc[3])
    assert out["arm"].tolist() == ["drug", "control", "other", "x"]
    assert out["d"].tolist() == ["low", "mid", 3.0, 4.0]                   # 1.0 matches "1"; unmapped kept
    assert out["group"].tolist() == ["DRUG + STANDARD CARE", "STANDARD CARE", "misc", "X"]


def test_map_escapes_and_errors():
    df = pd.DataFrame({"g": ["a;b", "c=d", "e|f", "plain"]})
    out = select_columns(df, [], [{"g2": r"g|map:a\;b=ab;c\=d=cd;e\|f=x\|y"}])
    assert out["g2"].tolist() == ["ab", "cd", "x|y", "plain"]
    for bad in ("g|map:", "g|map:a", "g|map:a=b=c"):
        with pytest.raises(ColumnError):
            select_columns(df, [], [bad])
    with pytest.raises(ColumnError) as e:
        select_columns(df, [], ["nope"])
    assert "|map:" in str(e.value)


def test_write_values_csv_columns_rescale_and_relabel(tmp_path):
    (tmp_path / "data").mkdir()
    ws = T.Workspace(tmp_path / "data", tmp_path / "run")
    ws.store.number("x/a/frac", 0.4567, "", "fraction a")
    ws.store.number("x/b/frac", 0.25, "", "fraction b")
    txt, err = T.execute(ws, "write_values_csv", {"filename": "pct.csv", "rows": [
        {"group": "ctl", "fraction": "[[x/a/frac]]"}, {"group": "tx", "fraction": "[[x/b/frac]]"}],
        "columns": [{"arm": "group|map:ctl=Control;tx=Treated"}, {"pct": "fraction|mul:100|round:1"}]})
    assert not err, txt
    out = pd.read_csv(tmp_path / "run" / "pct.csv")
    assert list(out.columns) == ["arm", "pct"] and out["arm"].tolist() == ["Control", "Treated"]
    assert out["pct"].tolist() == [45.7, 25.0]
    assert json.loads(txt)["preview"][0] == {"arm": "Control", "pct": 45.7}
    txt, err = T.execute(ws, "write_values_csv", {"filename": "bad.csv", "rows": [{"f": "[[x/a/frac]]"}],
                                                  "columns": ["missing"]})
    assert err and "unknown fields" in txt


def _arm_table(n, hr, seed):
    rng = np.random.default_rng(seed)
    arm = np.where(np.arange(n) % 2 == 0, "standard care", "drug + standard care")
    lam = math.log(2) / 30.0 * np.where(arm == "standard care", 1.0, hr)
    t, c = rng.exponential(1 / lam), rng.uniform(20, 70, n)
    return pd.DataFrame({"patient": [f"P{i + 1:04d}" for i in range(n)], "arm": arm,
                         "os_months": np.round(np.minimum(t, c), 3), "os_event": (t <= c).astype(int)})


def test_survival_write_table_relabels_without_a_custom_step(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    _arm_table(160, 0.6, 1).to_csv(d / "os_whole.csv", index=False)
    _arm_table(80, 0.5, 2).to_csv(d / "os_high.csv", index=False)
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = "Overall survival in two populations of a randomized trial (patients)."
    for pop in ("whole_data", "high"):
        txt, err = T.execute(ws, "survival_load", {"files": [f"os_{pop.split('_')[0]}.csv"], "dataset": pop})
        assert not err, txt
    txt, err = T.execute(ws, "survival_km", {"times": [24], "dataset": "all"})
    assert not err, txt
    txt, err = T.execute(ws, "survival_write_table", {
        "filename": "os.csv", "what": "medians", "dataset": "all",
        "columns": [{"population": "dataset|map:whole_data=all", "arm": "group|map:drug + standard care=drug",
                     "os_24m_pct": "surv_t24|mul:100|round:1"}]})
    assert not err, txt
    out = pd.read_csv(tmp_path / "run" / "os.csv")
    assert set(out["population"]) == {"all", "high"} and set(out["arm"]) == {"drug", "standard care"}
    assert out["os_24m_pct"].between(1, 100).all()
    assert "|map:" in T.TOOLS["survival_write_table"]["schema"]["function"]["description"]


# ------------------------------------------------------------------ 6. native call refused by the CLI
def _refused_stream(content, envelope_calls):
    return "\n".join(json.dumps(e) for e in [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "assay_analyze",
                                                       "input": {"plate_file": "p.csv", "dilution": "10"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True,
                                                  "content": "<tool_use_error>Error: No such tool available: "
                                                             "assay_analyze</tool_use_error>"}]}},
        {"type": "result", "subtype": "success", "is_error": False,
         "structured_output": {"content": content, "tool_calls": envelope_calls}}])


def test_a_refused_native_call_runs_and_the_model_is_told_it_exists(monkeypatch):
    c = P.CLIChatClient("claude")
    assert "No such tool available" in P.CLI_SYSTEM and "exists" in P.CLI_SYSTEM
    stream = _refused_stream("assay_analyze is not available here, so I'm reading the file instead. Reading it now.",
                             [{"name": "read_file", "arguments": {"name": "p.csv"}}])
    prompts = []

    def run(cmd, input=None, **k):
        prompts.append(input)
        return P.subprocess.CompletedProcess(cmd, 0, stdout=stream, stderr="")
    monkeypatch.setattr(P.subprocess, "run", run)
    tools = [{"type": "function", "function": {"name": n, "description": "d", "parameters": {}}}
             for n in ("assay_analyze", "read_file")]
    msgs = [{"role": "user", "content": "go"}]
    m = c.create(messages=msgs, tools=tools).choices[0].message
    # the refused call runs first (it was made first), then the reply's own calls; the words about the refusal go
    assert [x.function.name for x in m.tool_calls] == ["assay_analyze", "read_file"]
    assert json.loads(m.tool_calls[0].function.arguments) == {"plate_file": "p.csv", "dilution": "10"}
    assert "not available" not in m.content and m.content == "Reading it now."
    # the next request marks that call's result as a BioAnalyst tool's result that ran
    msgs += [{"role": "assistant", "content": m.content, "tool_calls": [
        {"id": x.id, "type": "function", "function": {"name": x.function.name, "arguments": x.function.arguments}}
        for x in m.tool_calls]},
        {"role": "tool", "tool_call_id": m.tool_calls[0].id, "content": '{"curve": "4pl"}'},
        {"role": "tool", "tool_call_id": m.tool_calls[1].id, "content": "a,b"}]
    stream = "\n".join(json.dumps(e) for e in [{"type": "result", "subtype": "success", "is_error": False,
                                                "structured_output": {"content": "ok", "tool_calls": []}}])
    c.create(messages=msgs, tools=tools)
    p = prompts[-1]
    note = "(BioAnalyst note: assay_analyze is a BioAnalyst tool and it exists"
    assert p.count(note) == 1 and p.index(note) < p.index('{"curve": "4pl"}')
    assert "executed the call anyway" in p
    assert "BioAnalyst note: read_file" not in p                    # a call listed in tool_calls is not marked


def test_a_refused_call_the_reply_repeats_runs_once(monkeypatch):
    c = P.CLIChatClient("claude")
    stream = _refused_stream("Retrying through tool_calls.",
                             [{"name": "assay_analyze", "arguments": {"plate_file": "p.csv", "dilution": 10}}])
    monkeypatch.setattr(P.subprocess, "run", lambda cmd, **k: P.subprocess.CompletedProcess(cmd, 0, stdout=stream,
                                                                                            stderr=""))
    tools = [{"type": "function", "function": {"name": "assay_analyze", "description": "d", "parameters": {}}}]
    m = c.create(messages=[{"role": "user", "content": "go"}], tools=tools).choices[0].message
    assert [(x.function.name, json.loads(x.function.arguments)) for x in m.tool_calls] == [
        ("assay_analyze", {"plate_file": "p.csv", "dilution": 10})]
    assert m.content == "Retrying through tool_calls." and not c.salvaged


# ------------------------------------------------------------------ 7. standards labelled s1..sN
CONCS = [1000.0, 500.0, 250.0, 125.0, 62.5, 31.25, 15.6, 0.0]


def _od(c):
    return 0.05 + (2.5 - 0.05) / (1 + (400.0 / c) ** 1.1) if c > 0 else 0.05


def _plate(d, std_label="s{k}"):
    """A 96-well ELISA-like plate: 8 standards in duplicate (columns 1-2) labelled s1..s8, 10 samples in duplicate."""
    rng = np.random.default_rng(3)
    lay, od = [], []
    for k, c in enumerate(CONCS):
        for col in (1, 2):
            w = f"{'ABCDEFGH'[k]}{col}"
            lay.append({"well": w, "label": std_label.format(k=k + 1)})
            od.append({"well": w, "od": _od(c) * (1 + rng.normal(0, 0.01))})
    truth = {}
    for j in range(10):
        c = float(rng.uniform(40, 800))
        truth[f"U{j + 1}"] = c
        for rep in range(2):
            i = j * 2 + rep
            w = f"{'ABCDEFGH'[i % 8]}{3 + i // 8}"
            lay.append({"well": w, "label": f"U{j + 1}"})
            od.append({"well": w, "od": _od(c) * (1 + rng.normal(0, 0.01))})
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(lay).to_csv(d / "map.csv", index=False)
    pd.DataFrame(od).to_csv(d / "od.csv", index=False)
    pd.DataFrame({"label": [std_label.format(k=k + 1) for k in range(8)], "conc": CONCS}).to_csv(d / "stds.csv",
                                                                                                 index=False)
    return truth


def _session(d, tmp_path):
    return PlateSession(ArtifactStore(tmp_path / "run"), resolve=lambda n: d / n)


def test_s_labels_are_samples_until_a_standards_table_names_them(tmp_path):
    d = tmp_path / "data"
    truth = _plate(d)
    s = _session(d, tmp_path)
    res = s.load("p", "map.csv", "od.csv")
    assert res["wells_by_role"] == {"sample": 36} and "look like numbered standards" in res["note"]
    with pytest.raises(PlateError) as e:
        s.protein_quant("p", model="4pl")
    assert "look like standards" in str(e.value)
    # the standards given to the quantification (a file or {label: conc}) make those wells the standards
    res = s.protein_quant("p", model="4pl", standards="stds.csv", dilution=10)
    assert res["standards_from_labels"] == [f"s{k}" for k in range(1, 9)]
    got = {r["sample"]: r for r in res["samples"]}
    assert set(got) == set(truth)
    for k, c in truth.items():
        if got[k]["status"] == "ok":
            assert abs(got[k]["conc"] / (10 * c) - 1) < 0.1, (k, got[k], c)


@pytest.mark.parametrize("label", ["s{k}", "Std {k}", "STD-{k}", "std{k}"])
def test_plate_load_takes_standards_from_a_table(tmp_path, label):
    d = tmp_path / "data"
    _plate(d, label)
    if label != "s{k}":         # std-like labels are standards on their own (concentrations still needed)
        assert {i.role for i in read_layout(d / "map.csv").values() if i.name.lower().startswith("std")} == {"standard"}
    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "plate_load", {"plate_file": "od.csv", "layout_file": "map.csv", "name": "p",
                                            "standards": "stds.csv"})
    assert not err, txt
    res = json.loads(txt)
    assert res["wells_by_role"] == {"standard": 16, "sample": 20} and len(res["standards"]) == 8
    assert "note" not in res
    txt, err = T.execute(ws, "plate_protein_quant", {"plate": "p", "model": "4pl", "units": "pg/mL"})
    assert not err, txt
    assert json.loads(txt)["curve"]["r2"] > 0.99


def test_plate_load_standards_dict_loose_match_and_replay(tmp_path):
    from benchanalyst.assays.platereader import replay
    d = tmp_path / "data"
    _plate(d)
    s = _session(d, tmp_path)
    res = s.load("p", "map.csv", "od.csv", standards={f"S {k + 1}": c for k, c in enumerate(CONCS)})
    assert res["wells_by_role"]["standard"] == 16
    s.protein_quant("p", model="4pl")
    r2 = replay({"ops": s.ops}, d, ArtifactStore(tmp_path / "run2"))
    assert r2.store.get("plate/p/curve/r2").value == pytest.approx(s.store.get("plate/p/curve/r2").value)
    with pytest.raises(PlateError):
        _session(d, tmp_path).load("q", "map.csv", "od.csv", standards={"zz1": 1.0})
