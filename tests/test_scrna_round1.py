"""scRNA tool changes from the round-1 confirmatory diagnosis (eval/SCRNA-DIAGNOSIS-2.md): unsupported reference
suggestions are not merged into real types, a one-file dataset is split by its donor column, the dominated-by-sample
finding says what earlier clusterings showed, and the output tables accept the sheet's column names."""

import json

import anndata as ad
import pandas as pd
import pytest

import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.scrna import CELL_TYPE, LOW_CONFIDENCE_TAG, ScrnaSession, _sample_column, replay
from benchanalyst.assays.scrna_reference import unsupported
from benchanalyst.synth_scrna import make_dataset


def _sug(label, score, nxt="fibroblast", margin=0.3, low=False):
    return {"label": label, "score": score, "next": nxt, "next_score": score - margin, "margin": margin,
            "markers": [("G1", 0.5), ("G2", 0.4)], "low_confidence": low}


@pytest.fixture(scope="module")
def processed(tmp_path_factory):
    root = tmp_path_factory.mktemp("r1")
    data = root / "task"
    info = make_dataset(data, seed=21, n_cells=250)
    s = ScrnaSession(ArtifactStore(root / "run"))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    s.markers(n=5)
    return data, info, s


# ------------------------------------------------------------------ unsupported suggestions
def test_unsupported_is_a_low_score_or_a_close_call_between_lineages():
    assert unsupported(_sug("fibroblast", 0.08))                                   # below LOW_SCORE
    assert not unsupported(_sug("fibroblast", 0.7))
    # hepatic stellate cells scored as hepatocyte through ambient RNA, with Schwann cell 0.02 behind
    assert unsupported(_sug("hepatocyte", 0.21, nxt="Schwann cell", margin=0.02))
    # a close call between two types of one lineage group is a subtype question, not an identity question
    assert not unsupported(_sug("conventional dendritic cell", 0.43, nxt="Langerhans cell", margin=0.02))
    assert not unsupported(_sug("macrophage", 0.48, nxt="classical monocyte", margin=0.02))
    assert unsupported(_sug("pericyte", 0.7, nxt="endothelial cell", margin=0.01))  # stromal vs endothelial


def test_unsupported_cluster_is_kept_apart_from_a_supported_one(processed, monkeypatch):
    """Round 1, fetal kidney: 1,987 nephron-progenitor cells scored 0.08 for fibroblast, the real fibroblasts 0.72;
    accepting both as 'fibroblast' merged two author types (ARI 0.41)."""
    _, _, s = processed
    fake = {"1": _sug("fibroblast", 0.72), "2": _sug("fibroblast", 0.08, nxt="mature dendritic cell", margin=0.02,
                                                     low=True),
            "3": _sug("mature dendritic cell", 0.1, low=True), "4": _sug("hepatocyte", 0.6),
            "5": _sug("hepatocyte", 0.21, nxt="Schwann cell", margin=0.02, low=True),
            "6": _sug("conventional dendritic cell", 0.45, nxt="Langerhans cell", margin=0.01, low=True),
            "7": _sug("Langerhans cell", 0.5)}
    monkeypatch.setattr(s, "_reference", lambda groupby="leiden", groups=None: {"suggested": fake})
    sug, _ = s._suggestions()
    assert sug["1"]["label"] == "fibroblast"
    assert sug["2"]["label"] == f"fibroblast {LOW_CONFIDENCE_TAG}" and sug["2"]["kept_apart"] == "fibroblast"
    assert "kept apart" in s._suggestion_text(sug["2"])
    # alone and unsupported: no supported cluster to merge into, but never the plain name (recent-papers fix C10)
    assert sug["3"]["label"] == f"mature dendritic cell {LOW_CONFIDENCE_TAG}" and sug["3"]["unsupported_alone"]
    assert sug["5"]["label"] == f"hepatocyte {LOW_CONFIDENCE_TAG}"
    assert sug["6"]["label"] == "conventional dendritic cell"     # subtype close call: unchanged
    assert fake["2"]["label"] == "fibroblast"                     # the cached reference result is not modified


def test_part_of_a_split_cluster_keeps_the_parent_type(processed, monkeypatch):
    """Round 1, colorectum stroma: parts of a split fibroblast cluster with ambient immunoglobulin or IL1R1 reads were
    named plasma cell (score 0.10) and innate lymphoid cell (0.13), splitting the fibroblasts."""
    _, _, s = processed
    monkeypatch.setattr(s, "split_parents", {"5": {"label": "fibroblast", "score": 0.6, "next": "smooth muscle cell",
                                                   "margin": 0.3},
                                             "5.1": {"label": "plasma cell", "score": 0.1, "next": "fibroblast",
                                                     "margin": 0.02}})
    fake = {"5.0": _sug("fibroblast", 0.5), "5.1.0": _sug("plasma cell", 0.1, low=True),
            "5.1.1": _sug("innate lymphoid cell", 0.13, low=True), "5.2": _sug("plasma cell", 0.6),
            "8": _sug("plasma cell", 0.1, low=True)}
    monkeypatch.setattr(s, "_reference", lambda groupby="leiden", groups=None: {"suggested": fake})
    sug, _ = s._suggestions()
    assert sug["5.1.0"]["label"] == "fibroblast" and sug["5.1.0"]["from_parent"] == "5"   # 5.1 itself unsupported
    assert sug["5.1.1"]["label"] == "fibroblast" and sug["5.1.1"]["own_label"] == "innate lymphoid cell"
    assert "split from" in s._suggestion_text(sug["5.1.1"])
    assert sug["5.2"]["label"] == "plasma cell"                   # a supported part keeps its own type
    assert sug["8"]["label"] == f"plasma cell {LOW_CONFIDENCE_TAG}"   # not split: kept apart from the real ones


def test_accept_suggested_takes_the_resolved_labels(processed, monkeypatch):
    data, info, s = processed
    real = s._reference("leiden")
    sug = {g: dict(v) for g, v in real["suggested"].items()}
    a, b = sorted(sug)[:2]
    sug[b] = _sug(sug[a]["label"], 0.05, low=True)                 # b: unsupported, same type as supported a
    monkeypatch.setattr(s, "_reference", lambda groupby="leiden", groups=None: {**real, "suggested": sug})
    s.annotate(accept_suggested=True)
    lab = s.proc.obs[CELL_TYPE].astype(str)
    grp = s.proc.obs["leiden"].astype(str)
    assert set(lab[grp == b]) == {f"{sug[a]['label']} {LOW_CONFIDENCE_TAG}"}
    assert set(lab[grp == a]) == {sug[a]["label"]}
    op = [o for o in s.ops if o["op"] == "annotate"][-1]
    assert op["mapping"][b].endswith(LOW_CONFIDENCE_TAG)          # replay keeps it without the reference


def test_subcluster_records_the_parent_suggestion_and_replays(processed, tmp_path):
    data, info, s = processed
    s.markers(n=5)
    big = s.proc.obs["leiden"].astype(str).value_counts().index[0]
    before = s._reference("leiden")["suggested"][big]["label"]
    s.subcluster([big], resolution=1.0)
    assert s.split_parents[big]["label"] == before
    s.markers(n=5)
    res = s.annotate(accept_suggested=True)
    assert res["n_groups"] == s.proc.obs["leiden"].nunique()
    tab = s.table("reference")
    assert "note" in tab.columns
    r = replay(json.loads(json.dumps(s.recipe())), data, ArtifactStore(tmp_path / "rep"))
    assert (r.proc.obs[CELL_TYPE].astype(str).values == s.proc.obs[CELL_TYPE].astype(str).values).all()
    assert r.split_parents == s.split_parents


# ------------------------------------------------------------------ samples from the donor column
def _one_file_with_donors(root, seed=22):
    data = root / "donors"
    make_dataset(data, seed=seed, n_samples_per_group=2, n_cells=150, layout="single")
    a = ad.read_h5ad(data / "cells.h5ad")
    a.obs = a.obs.rename(columns={"sample": "donor_id"})
    a.write_h5ad(data / "cells.h5ad")
    return data


def test_one_file_is_split_by_its_donor_column(tmp_path):
    """Round 1: 10 of 30 rc1 runs loaded the CELLxGENE file as one sample, wrote proportions, then reloaded with
    sample_key='donor_id' (often after a wrong 'donor') and redid QC, clustering and annotation."""
    data = _one_file_with_donors(tmp_path)
    ws = T.Workspace(data, tmp_path / "out")
    text, err = T.execute(ws, "scrna_load", {})
    assert not err, text
    res = json.loads(text)
    assert sorted(res["samples"]) == ["s1", "s2", "s3", "s4"] and "donor_id" in res["samples_from"]
    op = ws.assays["scrna"].ops[0]
    assert op["sample_key"] == "donor_id" and op["sample_key_from"] == "auto"
    r = replay(json.loads(json.dumps(ws.assays["scrna"].recipe())), data, ArtifactStore(tmp_path / "rep"))
    assert r.sample_names() == ["s1", "s2", "s3", "s4"]
    # an explicit sample_key wins; the session API (and so the replay of older recipes) does not guess
    text, err = T.execute(ws, "scrna_load", {"files": ["cells.h5ad"], "sample_key": "donor_id"})
    assert not err and "samples_from" not in json.loads(text)
    assert "sample_key_from" not in ws.assays["scrna"].ops[0]
    s = ScrnaSession(ArtifactStore(tmp_path / "plain"))
    s.load(["cells.h5ad"], lambda n: data / n)
    assert s.sample_names() == ["cells"]


def test_sample_column_needs_several_values_with_cells_each():
    obs = pd.DataFrame({"Donor_ID": ["a"] * 30 + ["b"] * 30, "tissue": "kidney"})
    assert _sample_column(obs) == "Donor_ID"
    assert _sample_column(pd.DataFrame({"donor_id": ["a"] * 60})) is None              # one value
    assert _sample_column(pd.DataFrame({"donor_id": [str(i) for i in range(60)]})) is None   # one cell each
    assert _sample_column(pd.DataFrame({"sample_id": ["x"] * 20 + ["y"] * 20,
                                        "donor_id": ["d"] * 40})) == "sample_id"


# ------------------------------------------------------------------ dominated-by-sample advice
def test_dominated_finding_says_what_earlier_clusterings_showed(processed, monkeypatch):
    """Round 1: runs re-ran scrna_process up to 35 times, switching batch_key on and off, while donor-dominated
    clusters stayed; the finding now says when another clustering will not remove them."""
    _, _, s = processed
    hit = [{"cluster": "3", "top_sample": "s1", "top_sample_pct": 91.0, "n_cells": 80}]
    monkeypatch.setattr(s, "_dominated_hits", lambda key: hit)
    monkeypatch.setattr(s, "process_history", [{"batch_key": None, "dominated": ["3"]}])
    first = s._dominated("leiden")[0]
    assert first.severity == "warn" and "once" in first.message and "acknowledge" in first.message
    s.process_history.append({"batch_key": "sample", "dominated": ["2"]})
    both = s._dominated("leiden")[0]
    assert "with and without batch_key" in both.message and "will not remove" in both.message
    assert both.evidence["clusterings_with_such_clusters"] == {"with_batch_key": 1, "without_batch_key": 1}
    assert both.samples == first.samples == ["s1"]


def test_process_records_its_history(processed):
    _, _, s = processed
    n = len(s.process_history)
    s.split_parents = {"3": {"label": "B cell", "score": 0.6, "next": "T cell", "margin": 0.4}}
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    assert len(s.process_history) == n + 1 and s.process_history[-1]["batch_key"] is None
    assert s.split_parents == {}                    # a new clustering: earlier splits say nothing about it
    s.markers(n=5)


def test_repeated_annotation_says_nothing_changed(processed):
    """Round 1: runs re-annotated with an unchanged mapping up to 29 times, or flipped one cluster between two names."""
    _, _, s = processed
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    s.markers(n=5)
    assert "repeat" not in s.annotate(accept_suggested=True)
    assert "same labels as scrna_annotate call 1 of 1" in s.annotate(accept_suggested=True)["repeat"]
    c = sorted(s.proc.obs["leiden"].astype(str).unique())[0]
    assert "repeat" not in s.annotate(accept_suggested=True, mapping={c: "unknown"})
    assert "call 1 of 3" in s.annotate(accept_suggested=True)["repeat"]       # back to the first labels
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)                              # a new clustering starts afresh
    s.markers(n=5)
    assert "repeat" not in s.annotate(accept_suggested=True)


# ------------------------------------------------------------------ output tables
def test_write_table_takes_the_sheet_column_names(tmp_path):
    """Round 1: 11 scrna_write_table errors in 30 rc1 runs, mostly format='wide' with long-table columns
    (cell_type, pct_of_cells) or a 'donor' column the table calls 'sample'."""
    data = _one_file_with_donors(tmp_path, seed=23)
    ws = T.Workspace(data, tmp_path / "out")

    def call(name, **args):
        text, err = T.execute(ws, name, args)
        assert not err, text
        return json.loads(text)
    call("scrna_load")
    call("scrna_process", n_hvg=500, n_pcs=20, resolution=0.5)
    call("scrna_markers", n=5)
    call("scrna_annotate", accept_suggested=True)
    r = call("scrna_write_table", filename="proportions.csv", what="proportions", format="wide",
             columns={"donor_id": "donor", "cell_type": "cell_type", "pct_of_cells": "pct_of_cells"})
    assert r["columns"] == ["donor_id", "cell_type", "pct_of_cells"] and len(r["notes"]) == 2
    df = pd.read_csv(tmp_path / "out" / "proportions.csv")
    assert set(df["donor_id"]) == {"s1", "s2", "s3", "s4"}
    assert abs(df.groupby("donor_id")["pct_of_cells"].sum() - 100).max() < 1e-6
    r = call("scrna_write_table", filename="labels.csv", what="cell_labels", columns={"cell_id": "cell_id",
                                                                                      "donor": "donor_id"})
    assert r["columns"] == ["cell_id", "donor"]
    wide = call("scrna_write_table", filename="wide.csv", what="proportions", format="wide")
    assert "notes" not in wide and wide["columns"][0] == "sample"
    text, err = T.execute(ws, "scrna_write_table", {"filename": "x.csv", "what": "proportions",
                                                    "columns": {"a": "nope"}})
    assert err and "unknown fields" in text and "sample" in text   # tablecols names the fields
