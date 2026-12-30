"""Round-3 writers (eval/RECENT-PAPERS-EVAL.md, next plan P0 1-3 and 5): the values agent runs computed in custom steps
are stored and written by the tools. Arithmetic column transforms (|neg, |add:X, |mul:X, |div:X), the ELISA standards
table, qPCR delta Cq and mean Cqs, bulk count-batch names and the up/down summary, animals per tumour group, and mean
nucleus volume per 3-D stack. Small synthetic data only."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import bulkrna
from benchanalyst.tablecols import ColumnError, select_columns
from test_recent_omics import _nb_counts, _two_genomes, _write_fc


# ------------------------------------------------------------------ tablecols arithmetic
def test_arithmetic_transforms_chain_left_to_right():
    df = pd.DataFrame({"dct": [1.5, -2.0, None], "conc": [1234.5, 10.0, 3.0], "wells": ["A1;A2", "B1", "C1"]})
    out = select_columns(df, [], [{"norm": "dct|neg|add:-5"}, {"n10": "dct|neg|add:10"}, {"ng": "conc|div:1000|round:3"},
                                  {"x2": "conc|mul:2"}, "wells|first"])
    assert out["norm"].tolist()[:2] == [-6.5, -3.0] and pd.isna(out["norm"].iloc[2])
    assert out["n10"].tolist()[:2] == [8.5, 12.0]
    assert out["ng"].tolist() == [1.234, 0.01, 0.003] and out["x2"].tolist() == [2469.0, 20.0, 6.0]
    assert out["wells"].tolist() == ["A1", "B1", "C1"]
    for bad in ("dct|add:x", "dct|div:0", "dct|pow:2", "dct|const:3"):
        with pytest.raises(ColumnError):
            select_columns(df, [], [bad])


def test_alias_lists_take_the_first_field_the_table_has():
    a = {"delta_cq": ["delta_cq", "mean_delta_cq"]}
    assert select_columns(pd.DataFrame({"mean_delta_cq": [1.0]}), [], ["delta_cq"], aliases=a)["delta_cq"].tolist() == [1.0]
    assert select_columns(pd.DataFrame({"delta_cq": [2.0], "mean_delta_cq": [1.0]}), [], ["Delta_Cq"],
                          aliases=a)["Delta_Cq"].tolist() == [2.0]


# ------------------------------------------------------------------ ELISA standards table
def test_elisa_standards_table(tmp_path):
    from benchanalyst.synth_elisa import make_plate
    d = tmp_path / "e"
    make_plate(d, seed=0, dilution=2)
    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv",
                                               "standards_file": "standards.csv", "dilution": 2, "name": "p1"})
    assert not err, txt
    res = json.loads(txt)
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "std.csv", "plate": "p1", "what": "standards", "columns": [
        "label", "conc_nominal", "od_mean", "back_calc", "recovery_pct", {"sd": "od_sd"}, "cv_pct", "status"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "std.csv")
    assert list(out.columns) == ["label", "conc_nominal", "od_mean", "back_calc", "recovery_pct", "sd", "cv_pct",
                                 "status"]
    stored = {r["label"]: r for r in res["standards"]}
    assert set(out["label"]) == set(stored) and list(out["conc_nominal"]) == sorted(out["conc_nominal"])
    for r in out.itertuples():
        assert abs(r.od_mean - stored[r.label]["od_mean"]) < 1e-3
        if r.conc_nominal > 0:
            assert abs(r.recovery_pct - 100 * r.back_calc / r.conc_nominal) < 1e-6
            assert r.status == "ok" if stored[r.label]["in_range"] else r.status.startswith("out of spec")
        else:                                    # the zero standard has no back-calculated value
            assert pd.isna(r.back_calc) and pd.isna(r.recovery_pct) and r.status == "zero standard"
    # the samples table is unchanged, and a sheet's names map through the aliases
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "s.csv", "plate": "p1"})
    assert not err and list(pd.read_csv(ws.out_dir / "s.csv").columns) == ["sample", "conc", "status"]
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "n.csv", "plate": "p1", "what": "standards",
                                                 "columns": ["standard", "nominal", "back_calculated", "recovery"]})
    assert not err, txt
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "x.csv", "plate": "p1", "what": "curves"})
    assert err


# ------------------------------------------------------------------ qPCR delta Cq and the sheet's scale
@pytest.fixture(scope="module")
def qpcr_ws(tmp_path_factory):
    from benchanalyst.synth_qpcr import make_run
    tmp = tmp_path_factory.mktemp("q")
    info = make_run(tmp / "plate", seed=11)
    ws = T.Workspace(tmp / "plate", tmp / "run")
    assert not T.execute(ws, "qpcr_load", {})[1]
    assert not T.execute(ws, "record_conditions", {"conditions": {s: {"treatment": g}
                                                                   for s, g in info["samples"].items()}})[1]
    txt, err = T.execute(ws, "qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"],
                                                          "control_group": "vehicle", "method": "livak"})
    assert not err, txt
    return ws


def test_qpcr_delta_cq_is_stored_and_written_on_the_sheet_scale(qpcr_ws):
    ws = qpcr_ws
    # an arithmetic constant must be one the sheet names (tablecols.check_constants)
    ws.sheet_text = "norm_value = 10 - delta Cq; norm = -5 - delta Cq"
    txt, err = T.execute(ws, "qpcr_write_table", {"filename": "g.csv", "what": "fold_changes", "columns": [
        {"group": "sample"}, "target", "mean_ct", "reference_ct", "delta_cq", {"norm_value": "delta_cq|neg|add:10"},
        "dct"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "g.csv")
    ok = out.dropna(subset=["delta_cq"])
    assert len(ok) and np.allclose(ok["delta_cq"], ok["mean_ct"] - ok["reference_ct"])
    assert np.allclose(ok["norm_value"], 10 - ok["delta_cq"])
    assert np.allclose(ok["dct"], ok["delta_cq"])                         # Livak: dCt is the plain Cq difference
    r = ok.iloc[0]
    base = f"qpcr/{r.target}/{r.group}"
    assert abs(ws.store.get(base + "/delta_cq").value - r.delta_cq) < 1e-9
    assert abs(ws.store.get(base + "/ct_target").value - r.mean_ct) < 1e-9
    assert abs(ws.store.get(base + "/ct_reference").value - r.reference_ct) < 1e-9
    # per biological group: mean Cqs and delta Cq, under the same sheet names
    txt, err = T.execute(ws, "qpcr_write_table", {"filename": "grp.csv", "what": "groups", "columns": [
        "group", "target", "mean_ct", "delta_cq", {"norm": "delta_cq|neg|add:-5"}]})
    assert not err, txt
    g = pd.read_csv(ws.out_dir / "grp.csv")
    assert np.allclose(g["norm"], -5 - g["delta_cq"])
    t, grp = g.iloc[0]["target"], g.iloc[0]["group"]
    assert abs(ws.store.get(f"qpcr/{t}/group/{grp}/mean_delta_cq").value - g.iloc[0]["delta_cq"]) < 1e-9


# ------------------------------------------------------------------ bulk: count-batch names and the summary
def _session(d, tmp, sheet="samples.csv", **kw):
    s = bulkrna.BulkSession(ArtifactStore(tmp))
    r = s.load(["counts_a.txt", "counts_b.txt"], resolve=lambda n: Path(d) / n, sample_sheet=sheet, organism="other",
               **kw)
    return s, r


def test_batch_names_from_file_names_a_bam_keyed_sheet_or_a_map(tmp_path):
    d = tmp_path / "d"
    _two_genomes(d)
    s, r = _session(d, tmp_path / "r0", sheet=None)              # no sheet: the differing part of the file names
    assert set(r["count_batches"]) == {"a", "b"} and r["batch_names_from"] == "the differing part of the file names"
    # a sheet keyed by BAM file names (featureCounts columns are BAM paths) still names the batches
    sh = pd.read_csv(d / "samples.csv")
    sh.insert(0, "bam_file", [f"{x}.bam" for x in sh.pop("sample")])
    sh.to_csv(d / "bam_sheet.csv", index=False)
    s, r = _session(d, tmp_path / "r1", sheet="bam_sheet.csv")
    assert set(r["count_batches"]) == {"A", "B"} and r["batch_names_from"] == "sample sheet column strain"
    assert s.sheet.loc[s.sample_names()[0], "strain"] in ("A", "B")
    # an explicit map wins: keyed by file name or by the automatic name
    s, r = _session(d, tmp_path / "r2", batch_names={"counts_a.txt": "Strain1", "B": "Strain2"})
    assert set(r["count_batches"]) == {"Strain1", "Strain2"} and r["batch_names_from"] == "batch_names"
    assert s.store.get("bulk/batch/Strain1/files").value == "counts_a.txt"
    assert s.store.get("bulk/batch/Strain2/n_samples").value == 6
    with pytest.raises(bulkrna.BulkError, match="name no count batch"):
        _session(d, tmp_path / "r3", batch_names={"nope.txt": "X"})
    with pytest.raises(bulkrna.BulkError, match="same name"):
        _session(d, tmp_path / "r4", batch_names={"A": "X", "B": "X"})
    # the names reach the DE tables, the summary, the methods text and a replay
    s, _ = _session(d, tmp_path / "r5", batch_names={"counts_a.txt": "Strain1", "counts_b.txt": "Strain2"})
    s.filter(group_field="condition")
    s.normalize()
    s.de("condition", contrasts="treated - control")
    assert set(s.table("de", "all")["count_batch"]) == {"Strain1", "Strain2"}
    summ = s.table("summary", fdr=0.01, min_lfc=1.0)
    assert list(summ.columns[:5]) == ["count_batch", "contrast", "genes_tested", "up", "down"]
    for row in summ.itertuples():
        t = s.de_runs[f"{row.count_batch}__treated_vs_control"]["table"]
        sig = (t["fdr"] <= 0.01) & (t["log2fc"].abs() > 1.0)
        assert row.up == int((sig & (t["log2fc"] > 0)).sum()) and row.down == int((sig & (t["log2fc"] < 0)).sum())
        assert row.genes_tested == int(t["p"].notna().sum())
        assert s.store.get(f"bulk/de/{row.count_batch}__treated_vs_control/summary/up").value == row.up
    assert summ["up"].sum() >= 20
    m = bulkrna.methods_text(s.recipe())
    assert "Strain1: counts_a.txt" in m and "names as given" in m and "FDR <= 0.01" in m and "> 1" in m
    s2 = bulkrna.replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    assert set(s2.batch_groups()) == {"Strain1", "Strain2"}


def test_bulk_tools_take_batch_names_and_write_the_summary(tmp_path):
    d = tmp_path / "d"
    _two_genomes(d)
    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "bulk_load", {"files": ["counts_a.txt", "counts_b.txt"], "sample_sheet": "samples.csv",
                                           "batch_names": {"A": "FNN23", "B": "FNV"}})
    assert not err, txt
    assert set(json.loads(txt)["count_batches"]) == {"FNN23", "FNV"}
    for name, args in (("bulk_filter", {"group_field": "condition"}), ("bulk_normalize", {}),
                       ("bulk_de", {"group_field": "condition", "contrasts": ["treated - control"]})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    txt, err = T.execute(ws, "bulk_write_table", {"filename": "summary.csv", "what": "summary", "fdr": 0.01,
                                                  "min_lfc": 1.5, "columns": [{"strain": "count_batch"}, "contrast",
                                                                              "genes_tested", "up", "down"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "summary.csv")
    assert list(out.columns) == ["strain", "contrast", "genes_tested", "up", "down"]
    assert set(out["strain"]) == {"FNN23", "FNV"}


def test_differing_parts_of_file_names():
    assert bulkrna._differing_parts(["counttable_fnn23", "counttable_fnv"]) == ["fnn23", "fnv"]
    assert bulkrna._differing_parts(["A_counts", "B_counts"]) == ["A", "B"]
    assert bulkrna._differing_parts(["x", "y"]) is None                   # nothing shared: keep the names
    assert bulkrna._differing_parts(["run_a_1", "run_a_1"]) is None


# ------------------------------------------------------------------ tumour: animals per group
def test_tumour_growth_stores_animals_per_group(tmp_path):
    from benchanalyst.synth_survival import make_study
    d = tmp_path / "t"
    make_study(d, seed=3, n_per_group=6)
    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "survival_load", {})
    assert not err, txt
    txt, err = T.execute(ws, "tumour_growth", {})
    assert not err, txt
    res = json.loads(txt)
    for g in res["groups"]:
        a = ws.store.get(g["n_animals_id"])
        assert a is not None and a.value == g["animals"] == 6 and a.unit == "animals"
    txt, err = T.execute(ws, "survival_write_table", {"filename": "g.csv", "what": "growth_available",
                                                      "columns": ["group", "day", {"n_mice": "n_animals"}, "n"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "g.csv")
    assert (out["n_mice"] == 6).all() and (out["n"] <= out["n_mice"]).all()


# ------------------------------------------------------------------ 3-D nuclei: mean volume per stack
def test_mean_nucleus_volume_per_stack(tmp_path):
    from benchanalyst.synth_ihc3d import make_stacks
    d = tmp_path / "z"
    make_stacks(d, n_stacks=2, layout="ome", cut=2, seed=0)
    ws = T.Workspace(d, tmp_path / "run")
    assert not T.execute(ws, "ihc3d_load", {})[1]
    ws.assays["ihc3d"].figures = False
    txt, err = T.execute(ws, "ihc3d_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})
    assert not err, txt
    txt, err = T.execute(ws, "ihc3d_write_table", {"filename": "summary.csv", "what": "stacks", "columns": [
        "stack", {"nuclei": "objects_count"}, {"mean_volume_um3": "volume_um3_mean"}, "volume_um3_median"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "summary.csv")
    sess = ws.assays["ihc3d"]
    for r in out.itertuples():
        o = sess.seg[r.stack]["objects"]
        comp = o[~o["touches_top_bottom"]]["volume_um3"]
        assert abs(r.mean_volume_um3 - comp.mean()) < 1e-6 and abs(r.volume_um3_median - comp.median()) < 1e-6
        assert abs(ws.store.get(f"ihc3d/{r.stack}/objects/volume_um3_mean").value - comp.mean()) < 1e-6
        assert r.nuclei == len(o)
