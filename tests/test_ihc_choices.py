"""A wrong IHC choice is hard to make silently (2026-12-02, eval/SEAAD-DIAGNOSIS-2.md).

Round 1 of the confirmatory comparison (SEA-AD NeuN) lost most of its error to choices the tools allowed without a
word: a requested per-nucleus call on nuclei that do not represent the stained cells, a switch to it after reading
'pct_of_nuclei > 100%' as impossible, and a summary that failed because the conditions were recorded under image
names. The synthetic tiles are test_ihc_marker's (DAB-filled somata, faint hematoxylin, granular neuropil).
"""

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools)
import benchanalyst.tools_study  # noqa: F401
from benchanalyst import methods
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.ihc import IhcError, IhcSession, find_images, replay
from benchanalyst.synth_ihc import make_images
from benchanalyst.tools import TOOLS, Workspace
from test_ihc_marker import write_set

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def soma(tmp_path_factory):
    d = tmp_path_factory.mktemp("soma") / "strong"
    return d, write_set(d, np.random.default_rng(7), 1.0)


@pytest.fixture(scope="module")
def nuclear(tmp_path_factory):
    d = tmp_path_factory.mktemp("nuclear") / "set"
    make_images(d, seed=11, n_images=6)
    return d


def _session(d, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(find_images(d))
    return s


def test_requested_nuclei_on_a_soma_stain_is_a_blocking_finding(soma, tmp_path):
    d, _ = soma
    s = _session(d, tmp_path / "r")
    s.segment(channel="hematoxylin")
    r = s.positive_cells(marker_channel="DAB", threshold="auto_batch", objects="nuclei", name="per_nucleus")
    assert r["objects"] == "nuclei"                               # the call is made as asked ...
    f = [x for x in s.findings if x.code == "ihc.nuclei_not_cells"]
    assert len(f) == 1 and f[0].severity == "block"               # ... and must be acknowledged to finish
    cc = r["cross_check"]
    assert list(r)[:4] == ["population", "objects", "objects_why", "cross_check"]
    assert cc["rerun_args"] == {"objects": "auto"} and f[0].evidence["rerun_args"] == {"objects": "auto"}
    assert r["stained_cells_vs_nuclei"]["pct_with_1_nucleus"] < 70
    assert f[0].evidence["stained_cells_vs_nuclei"] == r["stained_cells_vs_nuclei"]
    # the stained-cell density beside it is what objects='auto' reports
    m = s.positive_cells(marker_channel="DAB", threshold="auto_batch", name="neun_pos")
    assert m["objects"] == "marker"
    assert cc["stained_cells_density_per_mm2_pooled"] == pytest.approx(m["batch"]["density_per_mm2_pooled"], rel=0.01)
    k = sum(x["positive"] for x in r["images"])
    area = sum(x["tissue_area_mm2"] for x in r["images"])
    assert cc["per_nucleus_density_per_mm2_pooled"] == pytest.approx(k / area, rel=0.01)
    assert str(round(cc["stained_cells_density_per_mm2_pooled"])) in f[0].message
    # stored artifacts keep their ids
    assert s.store.get("ihc/S1_t1/per_nucleus/density_per_mm2") is not None
    # a ring or max is a per-nucleus measure 'auto' keeps too: no finding
    s.positive_cells(marker_channel="DAB", objects="nuclei", ring_px=3, name="ring")
    assert not [x for x in s.findings if x.code == "ihc.nuclei_not_cells" and x.evidence["population"] == "ring"]


def test_requested_nuclei_on_a_nuclear_stain_is_not_flagged(nuclear, tmp_path):
    s = _session(nuclear, tmp_path / "r")
    s.segment(nucleus_diameter_um=7.5)
    r = s.positive_cells(marker_channel="DAB", objects="nuclei")
    assert r["stained_cells_vs_nuclei"]["pct_with_1_nucleus"] >= 70
    assert "cross_check" not in r and not [x for x in s.findings if x.code == "ihc.nuclei_not_cells"]


def test_nuclei_auto_threshold_is_one_for_a_brightfield_batch(nuclear, tmp_path):
    s = _session(nuclear, tmp_path / "r")
    s.segment(nucleus_diameter_um=7.5)
    r = s.positive_cells(marker_channel="DAB", objects="nuclei", name="batch")
    assert len({x["threshold"] for x in r["images"]}) == 1
    assert all("one threshold for the batch" in x["threshold_how"] for x in r["images"])
    op = [o for o in s.ops if o["op"] == "positive_cells"][-1]
    assert op["threshold"] == "auto_batch"                        # the recipe says what ran
    assert "set once for all images" in methods.ihc_text(s.recipe(), [], {})
    same = s.positive_cells(marker_channel="DAB", objects="nuclei", threshold="auto_batch", name="ab")
    assert [x["positive"] for x in same["images"]] == [x["positive"] for x in r["images"]]
    per = s.positive_cells(marker_channel="DAB", objects="nuclei", threshold="auto_image", name="per_image")
    assert len({x["threshold"] for x in per["images"]}) > 1
    assert all(x["threshold_how"].startswith("isodata per image") for x in per["images"])
    one = s.positive_cells(marker_channel="DAB", objects="nuclei", images=[r["images"][0]["image"]], name="one")
    assert one["images"][0]["threshold_how"].startswith("isodata per image")   # one image: its own threshold
    mixed = s.positive_cells(marker_channel="DAB", objects="nuclei", name="mixed",
                             threshold={r["images"][0]["image"]: 0.3, "*": "auto"})
    assert mixed["images"][0]["threshold_how"] == "given"
    assert len({x["threshold"] for x in mixed["images"][1:]}) == 1
    with pytest.raises(IhcError, match="auto_image"):
        s.positive_cells(marker_channel="DAB", objects="nuclei", threshold="sometimes")
    s2 = replay(s.recipe(), find_images(nuclear), ArtifactStore(tmp_path / "replay"))
    for n in s.images:
        assert s2.pos["batch"]["images"][n]["positive"] == s.pos["batch"]["images"][n]["positive"]


def test_marker_mode_explains_more_cells_than_nuclei(soma, tmp_path):
    d, _ = soma
    ws = Workspace(d, tmp_path / "out")
    TOOLS["ihc_load"]["fn"](ws)
    ws.assays["ihc"].figures = False
    TOOLS["ihc_segment"]["fn"](ws, channel="hematoxylin", nucleus_diameter_um=18)   # far too large: few nuclei
    r = TOOLS["ihc_positive_cells"]["fn"](ws, threshold="auto_batch", name="neun_pos")
    assert r["objects"] == "marker"
    assert any(x["pct_positive"] > 100 for x in r["images"])
    f = [x for x in r["findings"] if x["code"] == "ihc.stained_cells_exceed_nuclei"]
    assert f and f[0]["severity"] == "info"                       # explains; does not block the run
    assert "nucleus_diameter_um=18" in f[0]["message"] and "undercount" in r["pct_of_nuclei_note"]
    TOOLS["record_conditions"]["fn"](ws, {n: {"region": "A"} for n in ws.assays["ihc"].images})
    summ = TOOLS["ihc_summarize"]["fn"](ws, group_by="region")
    keys = list(summ)
    assert "pct_of_nuclei_note" in summ and keys.index("pct_of_nuclei_note") < keys.index("groups")
    plain = TOOLS["ihc_summarize"]["fn"](ws)
    assert list(plain)[:2] == ["group_by", "pct_of_nuclei_note"]
    # a well-segmented batch has no note
    ws2 = Workspace(d, tmp_path / "out2")
    TOOLS["ihc_load"]["fn"](ws2)
    ws2.assays["ihc"].figures = False
    TOOLS["ihc_segment"]["fn"](ws2, channel="hematoxylin")
    r2 = TOOLS["ihc_positive_cells"]["fn"](ws2, threshold="auto_batch", name="neun_pos")
    assert "pct_of_nuclei_note" not in r2 and not [x for x in r2["findings"]
                                                   if x["code"] == "ihc.stained_cells_exceed_nuclei"]


def test_summarize_takes_conditions_recorded_under_image_names(soma, tmp_path):
    d, _ = soma
    ws = Workspace(d, tmp_path / "out")
    TOOLS["ihc_load"]["fn"](ws, sample_map={"S1_t1.tif": "A_1", "S2_t1.tif": "A_2", "S3_t1.tif": "B_1"})
    ws.assays["ihc"].figures = False
    TOOLS["ihc_positive_cells"]["fn"](ws, threshold="auto_batch", name="neun_pos")
    # the samples are A_1, A_2, B_1 but the conditions name the images (as a model did on SEA-AD H20.33.043)
    TOOLS["record_conditions"]["fn"](ws, {"S1_t1": {"region": "A"}, "S2_t1": {"region": "A"},
                                          "S3_t1": {"region": "B"}})
    res = TOOLS["ihc_summarize"]["fn"](ws, group_by="region")
    g = {r["region"]: r for r in res["groups"]}
    assert set(g) == {"A", "B"} and g["A"]["n_samples"] == 2
    assert "image names" in res["conditions_note"]
    assert ws.store.get("ihc/group/region/A/neun_pos/density_per_mm2_pooled") is not None
    ws.conditions = {"elsewhere": {"region": "C"}}
    with pytest.raises(IhcError, match="samples are"):
        ws.assays["ihc"].summarize(group_by="region", conditions=ws.conditions)


def _seaad_replay():
    spec = importlib.util.spec_from_file_location("seaad_replay", HERE.parent / "eval" / "seaad_replay.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_run(run, data_dir, calls):
    """A run folder as the agent writes it: meta.json and a trajectory with the tool calls (Python-repr lists of
    OpenAI-style calls, JSON-text arguments)."""
    run.mkdir(parents=True)
    (run / "meta.json").write_text(json.dumps({"data_dir": str(data_dir)}))
    lines = [json.dumps({"event": "start"})]
    for i, (name, args) in enumerate(calls, 1):
        tc = [{"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]
        lines.append(json.dumps({"event": "assistant", "turn": i, "tool_calls": repr(tc)}))
        lines.append(json.dumps({"event": "tool", "turn": i, "name": name, "is_error": "False", "result": "{}"}))
    (run / "trajectory.jsonl").write_text("\n".join(lines) + "\n")


def test_replay_harness_reruns_the_recorded_calls(soma, tmp_path):
    d, _ = soma
    rp = _seaad_replay()
    cond = {n: {"region": "A" if n != "S3_t1" else "B"} for n in ("S1_t1", "S2_t1", "S3_t1")}
    calls = [("read_file", {"name": "task.md"}), ("ihc_load", {"pixel_size_um": 0.5}),
             ("ihc_segment", {"channel": "hematoxylin"}),
             ("ihc_positive_cells", {"marker_channel": "DAB", "objects": "nuclei", "threshold": "auto_batch",
                                     "name": "neun_pos"}),
             ("record_conditions", {"conditions": cond}), ("ihc_summarize", {"group_by": "region"}),
             ("ihc_write_table", {"filename": "summary.csv", "what": "groups",
                                  "columns": json.dumps({"region": "region",
                                                         "neun_pos_per_mm2": "neun_pos_density_per_mm2_pooled"})}),
             ("finish", {"report": "done"})]
    run = tmp_path / "arm" / "seaad" / "agent_X_r1"
    _fake_run(run, d, calls)
    assert [c[1] for c in rp.tool_calls(run)][:3] == ["read_file", "ihc_load", "ihc_segment"]
    plain = rp.replay_one((None, tmp_path / "plain", run, False))
    comply = rp.replay_one((None, tmp_path / "comply", run, True))
    assert plain["summary_written"] and comply["summary_written"]
    assert plain["objects"] == ["nuclei"] and plain["complied"] == 0 and comply["complied"] == 1
    a = pd.read_csv(tmp_path / "plain" / "arm" / "agent_X_r1" / "summary.csv").set_index("region")
    b = pd.read_csv(tmp_path / "comply" / "arm" / "agent_X_r1" / "summary.csv").set_index("region")
    rec = json.loads((tmp_path / "comply" / "arm" / "agent_X_r1" / "replay.json").read_text())
    pos = next(c for c in rec["calls"] if c["tool"] == "ihc_positive_cells")
    assert pos["findings"] == ["ihc.nuclei_not_cells"] and pos["complied"]["args"] == {"objects": "auto"}
    assert not (a["neun_pos_per_mm2"] == b["neun_pos_per_mm2"]).all()   # the summary followed the re-run
