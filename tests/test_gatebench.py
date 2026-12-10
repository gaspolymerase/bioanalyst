"""The gate workbench's backend (revise.py, web_manual.py, assays/flow.py): a gate the scientist draws goes into a
finished analysis before its metrics (add_gate) or into an analysis built by hand as a step; a moved rectangle stays a
rectangle; one of a range gate's two cuts moves alone; "this sample only" in a hand-built analysis merges with the
other samples' shapes; and a cut copied from a gate inside another parent, where this parent has one peak, is
flagged (the HSCT benchmark's host Mac1+)."""

import json
from types import SimpleNamespace

import pytest

from benchanalyst import revise
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from test_flowboard import PANEL, run  # noqa: F401 - the finished flow analysis (module fixture)
from test_lab import _wait

NEW = {"kind": "add_gate", "target": "T_lo19", "tool": "flow_gate_2d",
       "args": {"name": "T_lo19", "parent": "T", "x": "FL1-H", "y": "FL2-H", "rectangle": [[300, 0], [1023, 300]]}}


def _stored(run_dir, aid):
    a = ArtifactStore.load(run_dir).get(aid)
    return None if a is None else a.value


def _tools(run_dir):
    out = []
    for line in (run_dir / "trajectory.jsonl").read_text().splitlines():
        e = json.loads(line)
        for c in e.get("tool_calls") or []:
            out.append((c["function"]["name"], json.loads(c["function"]["arguments"])))
    return out


def test_shape_changes_keep_the_kind_for_every_sample_and_merge_for_some():
    rect = {"name": "g", "parent": "root", "x": "a", "y": "b", "rectangle": [[0, 0], [1, 1]]}
    got = revise.apply_shape_change(rect, {"gate": "g", "rectangle": [[0.2, 0], [1, 2]]})
    assert got["rectangle"] == [[0.2, 0], [1, 2]] and "polygon" not in got
    ell = revise.apply_shape_change(rect, {"gate": "g", "ellipse": {"center": [0, 0], "axes": [1, 2], "angle": 10}})
    assert ell["ellipse"]["axes"] == [1, 2] and "rectangle" not in ell
    one = revise.apply_shape_change(rect, {"gate": "g", "polygon": {"s1": [[0, 0], [2, 0], [2, 2]]}})
    assert set(one["polygon"]) == {"*", "s1"} and one["polygon"]["*"] == [[0, 0], [1, 0], [1, 1], [0, 1]]
    assert "rectangle" not in one


def test_a_range_gate_moves_one_cut():
    ws = SimpleNamespace(flow=SimpleNamespace(channel_index=lambda ch: ch))
    args = {"name": "mid", "parent": "root", "rules": [{"channel": "CD3", "op": ">", "threshold": 100},
                                                       {"channel": "CD3", "op": "<", "threshold": 900}]}
    got = revise._apply_changes(ws, args, [{"gate": "mid", "channel": "CD3", "op": "<", "threshold": 700}])
    assert [r["threshold"] for r in got["rules"]] == [100, 700]
    both = revise._apply_changes(ws, args, [{"gate": "mid", "channel": "CD3", "threshold": 500}])
    assert [r["threshold"] for r in both["rules"]] == [500, 500]


def test_a_drawn_gate_goes_into_a_finished_analysis_before_its_metrics(run):  # noqa: F811
    c, jid = run.c, run.jid
    p = c.post(f"/api/runs/{jid}/board/preview", json={"changes": [NEW]})
    assert p.status_code == 200, p.text
    pre = p.json()
    assert not pre["errors"], pre["errors"]
    assert pre["populations"]["T_lo19"]["w1"]["after"] > 50
    new = c.post(f"/api/runs/{jid}/regate", json={"changes": [NEW]}).json()["id"]
    assert _wait(c, new, timeout=60)["status"] == "finished"
    nd = run.home / "runs" / new
    for s in ("w1", "k1"):
        assert _stored(nd, f"flow/{s}/T_lo19/pct_of_parent") == pytest.approx(pre["populations"]["T_lo19"][s]["after"])
        assert _stored(nd, f"flow/metric/pct_T_lo19/{s}") == pytest.approx(_stored(nd, f"flow/{s}/T_lo19/pct_of_parent"))
    names = [n for n, _ in _tools(nd)]
    assert names.index("flow_gate_2d") < names.index("flow_metric")
    gate = next(a for n, a in _tools(nd) if n == "flow_gate_2d")
    assert gate["rectangle"] == NEW["args"]["rectangle"]
    meta = json.loads((nd / "meta.json").read_text())
    assert not [e for e in meta["errors"] if "T_lo19" in e], meta["errors"]
    assert "drawn by the scientist" in (nd / "report.md").read_text()


def test_by_hand_a_drawn_gate_is_a_step_and_this_sample_only_merges(run):  # noqa: F811
    c = run.c
    mid = c.post("/api/manual/from-run", json={"run": run.jid}).json()["id"]
    r = c.post(f"/api/manual/{mid}/gate-changes", json={"changes": [NEW]})
    assert r.status_code == 200, r.text
    steps = r.json()["steps"]
    tools = [(s["tool"], (s.get("args") or {}).get("name")) for s in steps]
    i = tools.index(("flow_gate_2d", "T_lo19"))
    assert tools[i + 1] == ("flow_metric", "pct_T_lo19")
    assert i < tools.index(("flow_metric", "pct_t_of_live"))
    poly = [[350, 0], [1023, 0], [1023, 250], [350, 250]]
    r = c.post(f"/api/manual/{mid}/gate-changes", json={"changes": [{"gate": "T_lo19", "polygon": {"w1": poly}}]})
    assert r.status_code == 200, r.text
    st = next(s for s in r.json()["steps"] if (s.get("args") or {}).get("name") == "T_lo19")
    assert set(st["args"]["polygon"]) == {"*", "w1"} and st["args"]["polygon"]["w1"] == poly
    r = c.post(f"/api/manual/{mid}/gate-changes", json={"changes": [{"gate": "T_lo19", "rectangle": [[320, 0], [1023, 320]]}]})
    st = next(s for s in r.json()["steps"] if (s.get("args") or {}).get("name") == "T_lo19")
    assert st["args"]["rectangle"] == [[320, 0], [1023, 320]] and "polygon" not in st["args"]


def test_a_cut_copied_into_a_parent_with_one_peak_is_flagged(run, tmp_path):  # noqa: F811
    data = json.loads((run.dir / "meta.json").read_text())["data_dir"]
    ws = T.Workspace(data, tmp_path / "w")
    for name, args in [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL}),
                       ("flow_gate", {"name": "live", "parent": "root", "rules": [{"channel": "PI", "op": "<", "threshold": 500}]}),
                       ("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": 400}]}),
                       ("flow_gate", {"name": "B", "parent": "live", "rules": [{"channel": "CD3", "op": "<", "threshold": 400}]}),
                       ("flow_gate", {"name": "T19", "parent": "T", "rules": [{"channel": "CD19", "op": ">", "threshold": 400}]})]:
        text, err = T.execute(ws, name, args)
        assert not err, text
    text, err = T.execute(ws, "flow_gate", {"name": "B19", "parent": "B",
                                            "rules": [{"channel": "CD19", "op": ">", "threshold": 400}]})
    assert not err, text
    assert "copied_cut" in json.loads(text) and "its own split" in json.loads(text)["copied_cut"][0]
    from benchanalyst import verifier
    verifier.verify(ws)
    assert [f for f in ws.findings.items if f.code == "flow.cut_copied_across_parents"]
    # a cut chosen in each parent's own valley is not flagged
    text, err = T.execute(ws, "flow_gate", {"name": "B_dead", "parent": "B",
                                            "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})
    assert not err or "valley" in text
    assert "copied_cut" not in (json.loads(text) if not err else {})
