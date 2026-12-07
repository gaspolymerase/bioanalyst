"""The flow working board (flowboard.py): the board payload and events from a finished run, the plots drawn from the
stored events (every type, with the gate and the stored % label), backgating, the dry run behind the
threshold-adjusting layout (its numbers equal a real regate's, and it makes no version), apply to all samples vs one
sample, and board plots added to the final figures."""

import json
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst import flowboard as fb
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.web import create_app
from conftest import ScriptedClient, synth_sample, write_fcs
from test_lab import _wait

PANEL = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}
SAMPLES = {"w1": 0.30, "w2": 0.34, "w3": 0.32, "k1": 0.52, "k2": 0.58, "k3": 0.55}


def _steps():
    conds = {s: {"genotype": "WT" if s.startswith("w") else "KO", "subject": s} for s in SAMPLES}
    report = ("T cells: " + ", ".join(f"[[flow/metric/pct_t_of_live/{s}]]" for s in SAMPLES)
              + " of live cells; KO vs WT p = [[stats/pct_t_of_live/p]].")
    return [
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("record_conditions", {"conditions": conds})],
        [("flow_channel_summary", {"channel": "PI"})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]}),
         ("flow_gate", {"name": "B", "parent": "live", "rules": [{"channel": "CD3", "op": "<", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("compare_groups", {"name": "pct_t_of_live", "value_id": "flow/metric/pct_t_of_live/{sample}",
                             "group_field": "genotype", "design": "two_group", "order": ["WT", "KO"]})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": report})],
    ]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("board")
    data = tmp / "flow"
    data.mkdir()
    rng = np.random.default_rng(7)
    for s, ft in SAMPLES.items():
        x, _ = synth_sample(rng, frac_t=ft)
        # a shallower CD3 gap, so moving the cut changes the numbers
        x[:, 0] = np.where(x[:, 0] > 400, x[:, 0] - rng.uniform(0, 260, len(x)), x[:, 0] + rng.uniform(0, 200, len(x)))
        write_fcs(data / f"{s}.fcs", x)
    (data / "experiment.md").write_text("# Lung T cells\n\nSix mice, w1-w3 WT, k1-k3 KO.\n")
    client = ScriptedClient(_steps())
    home = tmp / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=30), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(data)], "title": "Lung T cells"}).json()["id"]
    st = _wait(c, jid, timeout=60)
    assert st["status"] == "finished", st
    return type("Run", (), {"c": c, "jid": jid, "dir": home / "runs" / jid, "home": home})


def _stored(run_dir, aid):
    a = ArtifactStore.load(run_dir).get(aid)
    return None if a is None else a.value


# ------------------------------------------------------------------ board payload and events
def test_board_payload_is_the_stored_gating(run):
    r = run.c.get(f"/api/runs/{run.jid}/board")
    assert r.status_code == 200, r.text
    b = r.json()
    names = [p["name"] for p in b["populations"]]
    assert names == ["root", "dead", "live", "T", "B"]
    pops = {p["name"]: p for p in b["populations"]}
    assert pops["T"]["kind"] == "threshold" and pops["T"]["x"] == "FL1-H" and pops["T"]["y"] == "FL2-H"
    assert pops["live"]["kind"] == "combine" and pops["live"]["like"] == "dead" and pops["live"]["inverse"]
    assert pops["root"]["children"] == ["dead", "live"]
    for s in SAMPLES:
        st = b["stats"]["T"][s]
        assert st["stored"] and st["pct_parent"] == pytest.approx(_stored(run.dir, f"flow/{s}/T/pct_of_parent"), abs=1e-3)
        assert st["count"] == round(_stored(run.dir, f"flow/{s}/T/count"))
        assert pops["T"]["thresholds"][s]["FL1-H"] == pytest.approx(_stored(run.dir, f"flow/{s}/gate/T/FL1-H"))
    assert {x["name"]: x["group"] for x in b["samples"]}["k1"] == "KO"
    assert b["metrics"][0]["name"] == "pct_t_of_live"
    t = b["tests"][0]
    assert t["name"] == "pct_t_of_live" and t["p"] == pytest.approx(_stored(run.dir, "stats/pct_t_of_live/p"))
    assert "logicle" in {c["pnn"]: c for c in b["channels"]}["FL1-H"]


def test_events_carry_every_population(run):
    e = run.c.get(f"/api/runs/{run.jid}/board/events", params={"sample": "k1"}).json()
    assert e["n_total"] == e["n_shown"] == 4000 and len(e["cols"]["FL1-H"]) == 4000
    bits = np.array(e["bits"])
    i = e["populations"].index("T")
    assert int(((bits >> i) & 1).sum()) == round(_stored(run.dir, "flow/k1/T/count"))
    small = run.c.get(f"/api/runs/{run.jid}/board/events", params={"sample": "k1", "max_n": 500, "channels": "FL1-H"}).json()
    assert small["n_shown"] == 500 and list(small["cols"]) == ["FL1-H"]
    assert run.c.get(f"/api/runs/{run.jid}/board/events", params={"sample": "nope"}).status_code == 409


# ------------------------------------------------------------------ plots from the stored events
@pytest.mark.parametrize("kind", fb.PLOT_TYPES)
def test_every_plot_type_draws_the_gate_and_the_stored_percentage(run, kind, tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    b = fb.session(run.dir)
    fig, ax = plt.subplots()
    labels = fb.draw_plot(ax, b, {"population": "T", "sample": "k2", "type": kind}, {"font_size": 8})
    pct = _stored(run.dir, "flow/k2/T/pct_of_parent")
    th = _stored(run.dir, "flow/k2/gate/T/FL1-H")
    assert dict(labels)["T"] == pytest.approx(pct)
    texts = [t.get_text() for t in ax.texts]
    assert f"T {pct:.1f}%" in texts and any(t.startswith("B ") for t in texts)
    if kind == "histogram":
        cuts = [ln.get_xdata()[0] for ln in ax.lines if str(ln.get_gid()).startswith("gate-T")]
    else:
        cuts = [p.get_x() for p in ax.patches if isinstance(p, Rectangle) and str(p.get_gid()) == "gate-T"]
        assert len(ax.collections) >= 1               # the events (dots, density, contours)
    assert cuts and cuts[0] == pytest.approx(th)      # the gate at the stored cut (linear gating scale)
    plt.close(fig)
    r = fb.render_plot(run.dir, {"population": "T", "sample": "k2", "type": kind}, tmp_path, pid=f"p_{kind}")
    svg = (tmp_path / f"p_{kind}.svg").read_text()
    assert f"T {pct:.1f}%" in svg and r["labels"][0]["pct"] == pytest.approx(next(v for n, v in labels if n == r["labels"][0]["population"]))
    w_pt = float(re.search(r'<svg[^>]*width="([\d.]+)pt"', svg).group(1))
    assert w_pt == pytest.approx(min(85 / 25.4, 3.4) * 72, abs=1)
    assert (tmp_path / f"p_{kind}.png").stat().st_size > 1000


def test_scales_and_channels(run, tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    b = fb.session(run.dir)
    for scale in fb.SCALES:
        fig, ax = plt.subplots()
        fb.draw_plot(ax, b, {"population": "T", "sample": "w1", "x": "CD3", "y": "PI", "scale": scale}, {"font_size": 8})
        assert ax.get_ylabel().startswith("PI")
        plt.close(fig)
    sc = b.scale("FL1-H", "logicle")
    raw = np.array([0.0, 100.0, 700.0])
    assert np.allclose(fb.inverse(sc, fb.forward(sc, raw)), raw, atol=1e-3)
    with pytest.raises(fb.BoardError):
        fb._plot_spec(b, {"population": "T", "type": "violin"})


def test_backgating_highlights_the_population_on_an_ancestor(run, tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    b = fb.session(run.dir)
    fig, ax = plt.subplots()
    fb.draw_plot(ax, b, {"population": "dead", "sample": "k3", "highlight": "T", "type": "dot"}, {"font_size": 8})
    hi = [c for c in ax.collections if c.get_label() == "T (backgated)"]
    assert hi and len(hi[0].get_offsets()) == round(_stored(run.dir, "flow/k3/T/count"))
    plt.close(fig)
    r = fb.render_plot(run.dir, {"population": "dead", "sample": "k3", "highlight": "T"}, tmp_path, pid="bg")
    assert "backgated" in r["legend"] and "dead" in r["title"] or "T" in r["title"]


def test_gating_strategy_row(run, tmp_path):
    r = fb.render_strategy(run.dir, {"population": "T", "sample": "w2"}, tmp_path, pid="strat")
    got = {x["population"]: x["pct"] for x in r["labels"]}
    assert set(got) == {"live", "T"}
    assert got["T"] == pytest.approx(_stored(run.dir, "flow/w2/T/pct_of_parent"))
    assert got["live"] == pytest.approx(_stored(run.dir, "flow/w2/live/pct_of_parent"))
    svg = (tmp_path / "strat.svg").read_text()
    assert f"T {got['T']:.1f}%" in svg and "→" in r["legend"]


def test_server_side_plot_is_fast(run):
    import time
    spec = json.dumps({"population": "T", "sample": "k1", "type": "contour"})
    run.c.get(f"/api/runs/{run.jid}/board/plot.svg", params={"spec": spec})        # warm (imports, session)
    t0 = time.time()
    r = run.c.get(f"/api/runs/{run.jid}/board/plot.svg", params={"spec": spec})
    assert r.status_code == 200 and r.text.lstrip().startswith(("<?xml", "<svg")) and time.time() - t0 < 1.0


# ------------------------------------------------------------------ the dry run and Apply
def _runs(home):
    return sorted(p.name for p in (home / "runs").iterdir())


def test_preview_equals_the_regate_and_makes_no_version(run):
    c, jid = run.c, run.jid
    key = c.get(f"/api/runs/{jid}/analysis").json()["key"]
    before_runs, before_v = _runs(run.home), c.get(f"/api/analyses/{key}/versions").json()["versions"]
    change = [{"gate": "T", "channel": "FL1-H", "threshold": 560}]
    r = c.post(f"/api/runs/{jid}/board/preview", json={"changes": change})
    assert r.status_code == 200, r.text
    p = r.json()
    assert not p["errors"]
    assert _runs(run.home) == before_runs                                 # nothing written as a run
    assert c.get(f"/api/analyses/{key}/versions").json()["versions"] == before_v
    assert p["populations"]["T"]["k1"]["after"] < p["populations"]["T"]["k1"]["before"]
    t = p["tests"][0]
    assert t["before"] == pytest.approx(_stored(run.dir, "stats/pct_t_of_live/p")) and t["after"] != t["before"]
    # Apply: the same change through the adjust-gates route; every number the dry run showed is the new version's
    new = c.post(f"/api/runs/{jid}/regate", json={"changes": change}).json()["id"]
    assert _wait(c, new, timeout=60)["status"] == "finished"
    nd = run.home / "runs" / new
    for pop, per in p["populations"].items():
        for s, v in per.items():
            assert v["after"] == pytest.approx(_stored(nd, f"flow/{s}/{pop}/pct_of_parent"), rel=1e-8), (pop, s)
            assert v["count_after"] == pytest.approx(_stored(nd, f"flow/{s}/{pop}/count"))
    for s, v in p["metrics"]["pct_t_of_live"].items():
        assert v["after"] == pytest.approx(_stored(nd, f"flow/metric/pct_t_of_live/{s}"), rel=1e-8)
    assert t["after"] == pytest.approx(_stored(nd, "stats/pct_t_of_live/p"), rel=1e-8)
    vs = c.get(f"/api/analyses/{key}/versions").json()["versions"]
    assert len(vs) == len(before_v) + 1 and vs[-1]["run"] == new
    # the stored numbers of the first version are unchanged
    assert _stored(run.dir, "flow/k1/T/pct_of_parent") == pytest.approx(p["populations"]["T"]["k1"]["before"], abs=1e-4)


def test_apply_to_all_samples_vs_this_sample_only(run):
    c, jid = run.c, run.jid
    b = c.get(f"/api/runs/{jid}/board").json()
    th = {s: v["FL1-H"] for s, v in next(x for x in b["populations"] if x["name"] == "T")["thresholds"].items()}
    one = c.post(f"/api/runs/{jid}/board/preview", json={"changes": [
        {"gate": "T", "channel": "FL1-H", "threshold": {**th, "k2": 600}}]}).json()["populations"]["T"]
    assert one["k2"]["after"] < one["k2"]["before"]
    assert all(one[s]["after"] == pytest.approx(one[s]["before"], abs=1e-6) for s in SAMPLES if s != "k2")
    allp = c.post(f"/api/runs/{jid}/board/preview", json={"changes": [
        {"gate": "T", "channel": "FL1-H", "threshold": 600}]}).json()["populations"]["T"]
    assert allp["k2"]["after"] == pytest.approx(one["k2"]["after"])
    assert sum(abs(allp[s]["after"] - allp[s]["before"]) > 0.05 for s in SAMPLES) >= 4
    new = c.post(f"/api/runs/{jid}/regate", json={"changes": [
        {"gate": "T", "channel": "FL1-H", "threshold": {**th, "k2": 600}}]}).json()["id"]
    assert _wait(c, new, timeout=60)["status"] == "finished"
    nd = run.home / "runs" / new
    assert _stored(nd, "flow/k2/gate/T/FL1-H") == 600
    assert _stored(nd, "flow/w1/gate/T/FL1-H") == pytest.approx(th["w1"])
    nb = c.get(f"/api/runs/{new}/board").json()
    assert nb["stats"]["T"]["k2"]["pct_parent"] == pytest.approx(one["k2"]["after"], abs=1e-3)


def test_preview_refuses_unknown_gates(run):
    r = run.c.post(f"/api/runs/{run.jid}/board/preview", json={"changes": [{"gate": "nope", "threshold": 3}]})
    assert r.status_code == 200 and r.json()["errors"]
    assert run.c.post(f"/api/runs/{run.jid}/board/preview", json={"changes": []}).status_code == 409


# ------------------------------------------------------------------ paper figures from the board
def test_board_plots_become_final_figure_panels(run):
    c, jid = run.c, run.jid
    r = c.post(f"/api/runs/{jid}/board/figure", json={"spec": {"kind": "flow_plot", "type": "zebra", "population": "T",
                                                               "sample": "k1", "x": "FL1-H", "y": "FL2-H"}})
    assert r.status_code == 200, r.text
    assert r.json()["letter"] and r.json()["svg"].endswith(".svg")
    r2 = c.post(f"/api/runs/{jid}/board/figure", json={"spec": {"kind": "flow_strategy", "population": "T", "sample": "k1"}})
    assert r2.status_code == 200, r2.text
    m = c.get(f"/api/runs/{jid}/final-figures").json()
    got = {p["id"]: p for p in m["panels"]}
    assert got["flowboard_1"]["kind"] == "method" and got["flowboard_2"]["board"] == "flow_strategy"
    pct = _stored(run.dir, "flow/k1/T/pct_of_parent")
    assert f"T {pct:.1f}%" in got["flowboard_1"]["legend"]
    assert "flowboard_1" in m["shown"] and "flowboard_2" in m["shown"]
    # a panel names stored results only: numbers, unknown populations and non-strings are refused
    for bad in ({"kind": "flow_plot", "population": "T", "sample": "k1", "values": [1, 2]},
                {"kind": "flow_plot", "population": "nope", "sample": "k1"},
                {"kind": "flow_plot", "population": "T", "sample": "k1", "x": 3},
                {"kind": "pie", "population": "T", "sample": "k1"}):
        assert c.post(f"/api/runs/{jid}/board/figure", json={"spec": bad}).status_code == 409
    # a new version of the analysis keeps its board panels
    new = c.post(f"/api/runs/{jid}/regate", json={"changes": [{"gate": "T", "channel": "FL1-H", "threshold": 500}]}).json()["id"]
    assert _wait(c, new, timeout=60)["status"] == "finished"
    m2 = c.get(f"/api/runs/{new}/final-figures").json()
    assert {"flowboard_1", "flowboard_2"} <= {p["id"] for p in m2["panels"]}
    assert c.delete(f"/api/runs/{jid}/board/figure/flowboard_2").status_code == 200
    assert "flowboard_2" not in {p["id"] for p in c.get(f"/api/runs/{jid}/final-figures").json()["panels"]}


def test_adjust_preview_for_other_assays(tmp_path):
    """"Adjust…" on a plate-reader analysis: the live effect is a dry run of the same new version."""
    from benchanalyst import synth_platereader as synth
    from test_adjust import _plate_steps
    task = tmp_path / "plates"
    synth.make_task(task, seed=1, parts=("viability",))
    client = ScriptedClient(_plate_steps())
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=12), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(task)], "title": "viability"}).json()["id"]
    assert _wait(c, jid)["status"] == "finished"
    n_runs = len(list((tmp_path / "home" / "runs").iterdir()))
    resp = [{"kind": "plate", "decision": "adjust", "ic50": "absolute"}]
    r = c.post(f"/api/runs/{jid}/adjust/preview", json={"responses": resp})
    assert r.status_code == 200, r.text
    rows = {x["id"]: x for x in r.json()["rows"]}
    assert rows["plate/viability/CMP-A/ic50_type"]["after"] == "absolute" and rows["plate/viability/CMP-A/ic50_type"]["changed"]
    assert len(list((tmp_path / "home" / "runs").iterdir())) == n_runs
    new = c.post(f"/api/runs/{jid}/adjust", json={"responses": resp}).json()["id"]
    assert _wait(c, new)["status"] == "finished"
    ic50 = rows["plate/viability/CMP-A/ic50"]["after"]
    assert ic50 == pytest.approx(_stored(tmp_path / "home" / "runs" / new, "plate/viability/CMP-A/ic50"), rel=1e-8)
    assert c.post(f"/api/runs/{jid}/adjust/preview", json={"responses": [{"kind": "plate", "decision": "approve"}]}).status_code == 409


def test_not_a_flow_run(tmp_path):
    with pytest.raises(fb.BoardError):
        fb.Board(tmp_path)
