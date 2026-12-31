"""The model-free replay of every assay, audited: a scripted analysis on synthetic data runs through the real harness
(agent.analyze with the scripted client), then `audit.audit(run, data, replay=True)` must PASS with no stored result
and no output value differing on replay. Two replay bugs reached real runs before this test existed (a flow run that
looked at the gating tree before gating, and scRNA runs that accepted suggested cell types); each case below uses the
tools an analysis of its assay commonly calls, those included.

The slow cases (scRNA, calcium, z-stacks) carry the `slow` marker; they still run by default
(`-m "not slow"` leaves them out)."""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from benchanalyst import agent, audit
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from conftest import TASK as FLOW_TASK
from conftest import ScriptedClient, synth_sample, write_fcs


# ------------------------------------------------------------------ scripted steps shared by every case
def _ack(messages):
    """Acknowledge every open finding the last verify / acknowledge returned (or look at the stored results)."""
    try:
        res = json.loads(messages[-1]["content"])
        items = res.get("open_findings") or res.get("remaining") or []
    except (json.JSONDecodeError, AttributeError, TypeError):
        items = []
    return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat in the report"})
            for f in items if f.get("key")] or [("list_artifacts", {"prefix": ""})]


def _cited(messages):
    """The first stored number with a finite value that a list_artifacts call returned."""
    for m in reversed(messages):
        if m.get("role") != "tool":
            continue
        try:
            items = json.loads(m["content"])
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(items, list):
            for a in items:
                if isinstance(a, dict) and a.get("kind") == "number" and isinstance(a.get("value"), (int, float)) \
                        and math.isfinite(a["value"]):
                    return a["id"]
    return None


def _finish(messages):
    aid = _cited(messages)
    text = "The analysis followed the recorded steps; data-quality findings are listed below."
    return [("finish", {"report": text + (f" One stored result: [[{aid}]]." if aid else "")})]


def _tail(prefix):
    """verify, acknowledge the findings, look up a result to cite, finish (again after a refusal)."""
    return [[("verify", {})], _ack, _ack, [("list_artifacts", {"prefix": prefix})]] + [_finish] * 5


CASES = {}
# stored results reproduce.py does not recompute, on purpose: the event counts behind flow_write_assignments' file (its
# cells are population labels) and the groups survival_load reads from the data table (inputs, not results)
NOT_REPLAYED_OK = {"flow/assignment_counts", "study/conditions"}


def case(name, slow=False):
    def reg(fn):
        CASES[name] = (fn, slow)
        return fn
    return reg


def _halves(samples, a="control", b="treated", field="group"):
    samples = sorted(samples)
    k = len(samples) // 2
    return {s: {field: a if i < k else b} for i, s in enumerate(samples)}


# ------------------------------------------------------------------ the cases
@case("flow")
def _flow(d):
    rng = np.random.default_rng(1)
    names = [f"s{i}" for i in range(1, 7)]
    for i, (s, ft) in enumerate(zip(names, [0.3, 0.35, 0.4, 0.6, 0.65, 0.7])):
        x, _ = synth_sample(rng, n=3000, frac_t=ft)
        write_fcs(d / f"{s}.fcs", x)
    (d / "task.md").write_text(FLOW_TASK.replace("Three FCS files (s1, s2, s3)", "Six FCS files (s1-s6)")
                               + "\ns1-s3 are controls, s4-s6 treated.\n")
    panel = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}
    return [
        [("read_file", {"name": "task.md"})],
        [("flow_load", {}), ("flow_declare_panel", {"panel": panel})],
        [("flow_tree", {})],                                   # before any gate: round-5 replay bug 1
        [("flow_channel_summary", {"channel": "PI"})],
        [("flow_gate", {"name": "dead", "parent": "root",
                        "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]}),
         ("flow_gate", {"name": "B", "parent": "live", "rules": [{"channel": "CD3", "op": "<", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("record_conditions", {"conditions": _halves(names)})],
        [("compare_groups", {"name": "t_of_live", "value_id": "flow/metric/pct_t_of_live/{sample}",
                             "group_field": "group", "design": "two_group", "order": ["control", "treated"]})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}}),
         ("flow_write_assignments", {"filename": "predictions.csv", "populations": ["dead", "T", "B"]})],
        *_tail("flow/metric"),
    ]


@case("elisa")
def _elisa(d):
    from benchanalyst.synth_elisa import make_plate
    make_plate(d, seed=3, dilution=2)
    return [
        [("read_file", {"name": "task.md"})],
        [("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv",
                            "standards_file": "standards.csv", "dilution": 2, "name": "plate"})],
        [("write_elisa_csv", {"filename": "concentrations.csv", "plate": "plate",
                              "columns": ["sample", {"conc": "conc|round:4"}, "status"]})],
        *_tail("elisa/plate/fit"),
    ]


@case("multiplex")
def _multiplex(d):
    from benchanalyst.synth_multiplex import make_plate
    make_plate(d, seed=1, fmt="xponent")
    return [
        [("read_file", {"name": "experiment.md"})],
        [("multiplex_load", {})],
        [("multiplex_analyze", {})],
        [("record_conditions", {"conditions": {f"S{i:02d}": {"group": "control" if i <= 12 else "LPS"}
                                               for i in range(1, 25)}})],
        [("multiplex_compare_groups", {"group_field": "group", "design": "two_group", "order": ["control", "LPS"]})],
        [("multiplex_write_table", {"filename": "cytokines.csv", "what": "long",
                                    "columns": ["sample", "analyte", "conc", "status"]})],
        *_tail("mplex/"),
    ]


@case("platereader")
def _platereader(d):
    from benchanalyst.synth_platereader import make_task
    make_task(d, seed=0)
    reads = {"firefly": "luciferase.csv#1", "renilla": "luciferase.csv#2"}
    return [
        [("read_file", {"name": "task.md"})],
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"}),
         ("plate_load", {"plate_file": "bca.csv", "layout_file": "bca_layout.csv", "name": "bca"}),
         ("plate_load", {"reads": reads, "layout_file": "luciferase_layout.csv", "name": "luc",
                         "readout": "luminescence"})],
        [("plate_qc", {"plate": "viability"}),
         ("plate_dose_response", {"plate": "viability"}),
         ("plate_protein_quant", {"plate": "bca"}),
         ("plate_reporter", {"plate": "luc", "read": "firefly", "normalizer": "renilla"})],
        [("plate_write_table", {"filename": "ic50.csv", "what": "ic50",
                                "columns": ["compound", "ic50", "ci_low", "ci_high", "hill", "status"]}),
         ("plate_write_table", {"filename": "protein.csv", "what": "protein", "columns": ["sample", "conc", "status"]}),
         ("plate_write_table", {"filename": "reporter.csv", "what": "reporter",
                                "columns": ["condition", {"fold": "fold_change"}]})],
        *_tail("plate/viability"),
    ]


@case("qpcr")
def _qpcr(d):
    from benchanalyst.synth_qpcr import make_run
    info = make_run(d, seed=11)
    conditions = {s: {"treatment": g} for s, g in info["samples"].items()}
    return [
        [("read_file", {"name": "task.md"})],
        [("qpcr_load", {})],
        [("qpcr_standard_curve", {})],
        [("record_conditions", {"conditions": conditions})],
        [("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        *_tail("qpcr/IL6"),
    ]


@case("bulk")
def _bulk(d):
    from benchanalyst.synth_bulkrna import make_counts
    make_counts(d, fmt="nfcore", seed=17, n_per_group=3, n_genes=1500)
    return [
        [("read_file", {"name": "experiment.md"})],
        [("bulk_load", {})], [("bulk_qc", {})],
        [("bulk_filter", {"group_field": "condition"})], [("bulk_normalize", {"method": "tmm"})],
        [("bulk_de", {"group_field": "condition", "contrasts": "treated - control"})],
        [("bulk_write_table", {"filename": "de_results.csv", "what": "de"})],
        *_tail("bulk/de"),
    ]


@case("proteomics")
def _proteomics(d):
    from benchanalyst.synth_proteomics import make_proteins
    make_proteins(d, fmt="maxquant", seed=13, n_proteins=800)
    return [
        [("read_file", {"name": "experiment.md"})],
        [("prot_load", {})], [("prot_filter", {"group_field": "condition"})], [("prot_process", {})],
        [("prot_qc", {})], [("prot_missingness", {"group_field": "condition"})],
        [("prot_impute", {"method": "downshift"})],
        [("prot_de", {"group_field": "condition"})],
        [("prot_write_table", {"filename": "proteins_de.csv", "what": "de"})],
        *_tail("prot/de"),
    ]


@case("westernblot")
def _westernblot(d):
    from benchanalyst.synth_westernblot import make_blot
    truth = make_blot(d, seed=1)
    labels = list(truth.label)
    return [
        [("read_file", {"name": "task.md"})],
        [("wb_load", {})],
        [("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8, "lane_labels": labels})],
        [("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"})],
        [("wb_detect_bands", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
         ("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_quantify", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
         ("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_GAPDH",
                           "loading": "GAPDH", "control_lanes": [1]})],
        [("wb_write_table", {"filename": "ratios.csv", "what": "lanes"})],
        *_tail("wb/blot1_pAKT"),
    ]


@case("gel")
def _gel(d):
    from benchanalyst.synth_gel import LADDER_NAMES, make_gel
    t = make_gel(d, seed=4)
    n = len(t["lanes"])
    controls = {str(k): ("NTC" if ln["role"] == "ntc" else ln["expected"])
                for k, ln in enumerate(t["lanes"], 1) if ln["role"] in ("ntc", "control")}
    return [
        [("read_file", {"name": "experiment.md"})],
        [("gel_load", {})],
        [("gel_detect_lanes", {"gel": "gel1", "n_lanes": n, "lane_labels": [ln["label"] for ln in t["lanes"]]})],
        [("gel_ladder", {"gel": "gel1", "lanes": [1, n], "ladder": LADDER_NAMES[t["ladder"]]})],
        [("gel_detect_bands", {"gel": "gel1"})],
        [("gel_genotype", {"gel": "gel1", "alleles": {"WT": [300], "KO": [450]}, "controls": controls})],
        [("gel_write_table", {"filename": "genotypes.csv", "what": "genotypes",
                              "columns": {"lane": "lane", "sample": "sample", "genotype": "genotype"}})],
        *_tail("gel/gel1"),
    ]


@case("if")
def _if(d):
    from benchanalyst.synth_if import make_if_images
    make_if_images(d, seed=12, n_images=4, n_samples=2)
    return [
        [("read_file", {"name": "task.md"})],
        [("ihc_load", {})],
        [("ihc_qc", {})],
        [("ihc_segment", {"nucleus_diameter_um": 9})],
        [("ihc_cell_intensities", {"ring_um": 4})],
        [("ihc_positive_combinations", {"markers": ["GFP", "RFP"], "threshold": "auto"}),
         ("ihc_colocalization", {"channel_a": "GFP", "channel_b": "RFP", "per_cell": True})],
        [("exclude_samples", {"samples": ["ctrl_GFP_only", "ctrl_RFP_only"], "reason": "single-stained controls"})],
        [("ihc_summarize", {})],
        [("ihc_write_table", {"filename": "if_fields.csv", "what": "images", "columns": {
            "image": "image", "sample": "sample", "cells": "cells_count", "gfp_pos_pct": "gfp_pos_pct_of_cells",
            "rfp_pos_pct": "rfp_pos_pct_of_cells", "double_pos_count": "gfp_pos_rfp_pos_count",
            "double_pos_pct": "gfp_pos_rfp_pos_pct_of_cells", "pearson_r": "coloc_gfp_rfp_pearson",
            "manders_m1": "coloc_gfp_rfp_manders_m1", "manders_m2": "coloc_gfp_rfp_manders_m2"}}),
         ("ihc_write_table", {"filename": "if_cells.csv", "what": "cells"})],
        *_tail("ihc/sample"),
    ]


@case("ihc")
def _ihc(d):
    from benchanalyst.synth_ihc import make_images
    make_images(d, seed=2, n_images=4, n_samples=2, size=384)
    return [
        [("read_file", {"name": "task.md"})],
        [("ihc_load", {})],
        [("ihc_qc", {})],
        [("ihc_segment", {"nucleus_diameter_um": 7.5})],
        [("ihc_positive_cells", {"marker_channel": "DAB", "threshold": "auto"}),
         ("ihc_stained_area", {"channel": "DAB"})],
        [("ihc_summarize", {})],
        [("ihc_write_table", {"filename": "ihc_images.csv", "what": "images"}),
         ("ihc_write_table", {"filename": "ihc_samples.csv", "what": "samples"})],
        *_tail("ihc/sample"),
    ]


@case("zstack", slow=True)
def _zstack(d):
    from benchanalyst.synth_ihc3d import make_stacks
    make_stacks(d, n_stacks=2, shape=(16, 96, 96), n_nuclei=8, touching_pairs=1, seed=11)
    (d / "experiment.md").write_text("# Ki67 in organoids\n\nZ-stacks, DAPI / Ki67 / FISH, voxel 1.0 x 0.3 x 0.3 um. "
                                     "Count nuclei and Ki67-positive nuclei per stack in `summary.csv`.\n")
    return [
        [("ihc3d_load", {})], [("ihc3d_qc", {})],
        [("ihc3d_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})],
        [("ihc3d_positive", {"marker_channel": "Ki67"})],
        [("ihc3d_project", {"method": "max", "channels": ["DAPI"]})],
        [("ihc_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})],
        [("ihc3d_summarize", {})],
        [("ihc3d_write_table", {"filename": "summary.csv", "what": "stacks"})],
        *_tail("ihc3d/stack01"),
    ]


@case("calcium", slow=True)
def _calcium(d):
    from benchanalyst.synth_calcium import make_set
    make_set(d, samples=("wt1", "ko1"), shape=(260, 72, 72), n_cells=8, seed=31)
    (d / "experiment.md").write_text("# Spontaneous activity\n\nGCaMP6s two-photon movies at 10 Hz, 1 um pixels, "
                                     "somata ~10 um. wt1 wild type, ko1 knockout. Report the event rate per sample "
                                     "in `summary.csv`.\n")
    return [
        [("calcium_load", {"frame_rate_hz": 10})], [("calcium_motion_correct", {})],
        [("calcium_detect_rois", {"cell_diameter_um": 10})], [("calcium_traces", {"remove_rois": "flagged"})],
        [("calcium_events", {})], [("calcium_summarize", {})],
        [("calcium_write_table", {"filename": "summary.csv", "what": "samples"})],
        *_tail("calcium/sample"),
    ]


@case("survival")
def _survival(d):
    from benchanalyst.synth_survival import make_survival_table
    make_survival_table(d, seed=3)
    return [
        [("read_file", {"name": "experiment.md"})],
        [("survival_load", {})],
        [("survival_km", {})], [("survival_cox", {})],
        [("survival_write_table", {"filename": "medians.csv", "what": "medians"})],
        *_tail("survival/"),
    ]


@case("tumour")
def _tumour(d):
    """A study with caliper measurements and survival: the tumour tools, and the sheet's medians too."""
    from benchanalyst.synth_survival import make_study
    make_study(d, seed=5)
    return [
        [("read_file", {"name": "experiment.md"})],
        [("survival_load", {})],
        [("tumour_growth", {})], [("tumour_tgi", {"day": 14})], [("tumour_mixed_model", {})],
        [("survival_km", {})],
        [("survival_write_table", {"filename": "tgi.csv", "what": "tgi"}),
         ("survival_write_table", {"filename": "medians.csv", "what": "medians"})],
        *_tail("tumour/tgi"),
    ]


def _split_t_cells(d, seed=0, lam=2.0):
    """Give the synthetic T cells CD8A/CD8B (half of them) or CD4/CD40LG (the other half), weakly enough that one
    cluster holds both: scrna_annotate then names that cluster's cells part by part (the mixed-cluster split)."""
    import anndata as ad
    import pandas as pd
    from scipy import sparse

    from benchanalyst.synth_scrna import truth_dir
    rng = np.random.default_rng(seed)
    truth = pd.read_csv(truth_dir(d) / "cells.csv")
    for f in sorted(d.glob("*.h5ad")):
        a = ad.read_h5ad(f)
        t = truth[truth["sample"] == f.stem].set_index("cell_id").reindex(a.obs_names)["cell_type"].to_numpy()
        cd8 = (t == "T cell") & (rng.random(len(t)) < 0.5)
        cd4 = (t == "T cell") & ~cd8
        rate = np.full((len(t), 4), 0.05)
        rate[cd8, :2] = lam
        rate[cd4, 2:] = lam
        extra = sparse.csr_matrix(rng.poisson(rate).astype(a.X.dtype))
        var = pd.concat([a.var, pd.DataFrame({"gene_ids": [f"ENSGT{i:07d}" for i in range(4)]},
                                             index=["CD8A", "CD8B", "CD4", "CD40LG"])])
        ad.AnnData(X=sparse.hstack([a.X, extra]).tocsr(), obs=a.obs, var=var).write_h5ad(f)


def _accept_naming_b(messages):
    """accept_suggested with a mapping for one cluster (the B cells, named as suggested): that cluster is the
    caller's own, the others are taken part by part."""
    sug = json.loads(messages[-1]["content"]).get("suggested_mapping") or {}
    b = next((c for c, t in sug.items() if t == "B cell"), None)
    return [("scrna_annotate", {"accept_suggested": True, **({"mapping": {b: "B cell"}} if b else {})})]


def _scrna_split(run):
    """The case exercises the split: one cluster's cells carry two labels."""
    import pandas as pd
    lab = pd.read_csv(run / "cell_labels.csv")
    ccol = next(c for c in ("cluster", "leiden") if c in lab.columns)
    tcol = next(c for c in ("cell_type", "label") if c in lab.columns)
    assert (lab.groupby(ccol)[tcol].nunique() > 1).any(), "no cluster was named part by part"


@case("scrna", slow=True)
def _scrna(d):
    from benchanalyst.synth_scrna import make_dataset
    make_dataset(d, seed=6, n_cells=250, n_genes=500)
    _split_t_cells(d)
    return [
        [("read_file", {"name": "task.md"})],
        [("scrna_load", {"sample_sheet": "samples.csv"})],
        [("scrna_qc_summary", {"doublets": False})],
        [("scrna_filter", {"min_genes": 50, "max_pct_mito": 25})],
        [("scrna_process", {"n_hvg": 400, "n_pcs": 15, "resolution": 0.5})],
        [("scrna_markers", {"n": 5})],
        _accept_naming_b,                                     # round-5 replay bug 2
        [("scrna_pseudobulk_de", {"cell_type": "classical monocyte", "group_key": "condition",
                                  "group_a": "control", "group_b": "treated"}),
         ("scrna_composition", {"group_key": "condition", "group_a": "control", "group_b": "treated"})],
        [("scrna_write_table", {"filename": "cell_labels.csv", "what": "cell_labels"}),
         ("scrna_write_table", {"filename": "proportions.csv", "what": "proportions"}),
         ("scrna_write_table", {"filename": "de_monocyte.csv", "what": "de"})],
        *_tail("scrna/"),
    ], _scrna_split


# ------------------------------------------------------------------ the test
def _params():
    return [pytest.param(n, marks=[pytest.mark.slow] if slow else [], id=n) for n, (_, slow) in CASES.items()]


@pytest.mark.parametrize("name", _params())
def test_scripted_run_replays_and_audit_passes(name, tmp_path):
    build, _ = CASES[name]
    data = tmp_path / "data"
    data.mkdir()
    steps = build(data)
    steps, check = steps if isinstance(steps, tuple) else (steps, None)
    run = tmp_path / "run"
    meta = agent.analyze(data, run, AgentConfig(max_turns=len(steps) + 10), client=ScriptedClient(steps))
    assert meta["finished"], meta
    if check:
        check(run)
    errors = [e for e in map(json.loads, (run / "trajectory.jsonl").read_text().splitlines())
              if e.get("event") == "tool" and e.get("is_error") and e.get("name") != "finish"]
    assert not errors, [(e["name"], str(e.get("content") or e.get("result") or "")[:300]) for e in errors]
    res = audit.audit(run, data, replay=True, timeout=900, write=False)
    rep = res.get("replay") or {}
    assert rep.get("ok"), rep.get("error") or rep.get("stderr_tail")
    assert rep["artifacts"]["mismatch"] == 0, rep["mismatch"]
    bad = {n: c["mismatch"] for n, c in res["cells"].items() if c["counts"].get("mismatch")}
    assert not bad, bad
    assert res["verdict"] == "PASS", [r for r in res["reasons"] if r["level"] != "note"]
    # every output value a stored result backs is reproduced by the replay, not only traced
    traced = {n: c["counts"]["traced"] for n, c in res["cells"].items() if c["counts"].get("traced")}
    assert not traced, (traced, rep["artifacts"])
    # and every stored result is recomputed, but for the few tables that only describe the inputs or a writer's file
    recorded, replayed = ArtifactStore.load(run), ArtifactStore.load(Path(rep["folder"]))
    left = sorted(k for k, a in recorded.items.items()
                  if a.kind != "figure" and k not in replayed.items and k not in NOT_REPLAYED_OK)
    assert not left, left


def test_session_adjusted_p_values_are_recomputed_from_replayed_tests(tmp_path):
    """Holm/BH p-values across a session's tests (stats/session/...) are recomputed from the replayed p-values of
    their family; a family the replay did not recompute in full, or a record without its own test, is left out."""
    from benchanalyst import stats
    from benchanalyst.study_replay import replay_session_adjustments
    rec = ArtifactStore(tmp_path / "run")
    fam = ["stats/a/p", "stats/b/p", "stats/c/p"]
    ps = [0.01, 0.04, 0.03]
    holm = stats.p_adjust(ps, "holm")
    for i, (pid, p) in enumerate(zip(fam, ps)):
        rec.number(pid, p)
        prov = {"tool": "stats_audit", "family": fam, "method": "Holm", "p_id": pid}
        rec.number(f"stats/session/{pid.split('/')[1]}/p_holm", holm[i], provenance=prov)
    rec.number("stats/session/old/p_holm", 0.5, provenance={"tool": "stats_audit", "family": fam, "method": "Holm"})
    rec.save()
    rep = ArtifactStore(tmp_path / "replay")
    for pid, p in zip(fam[:2], ps[:2]):
        rep.number(pid, p)
    assert replay_session_adjustments(tmp_path / "run", rep) == []          # stats/c/p not replayed
    rep.number("stats/c/p", 0.03)
    done = replay_session_adjustments(tmp_path / "run", rep)
    assert sorted(done) == ["stats/session/a/p_holm", "stats/session/b/p_holm", "stats/session/c/p_holm"]
    assert [rep.get(i).value for i in sorted(done)] == pytest.approx(holm)
