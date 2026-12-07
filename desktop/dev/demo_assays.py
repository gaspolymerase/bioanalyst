"""Finished demo analyses of the plate reader, qPCR, a translocation imaging plate, a western blot and scRNA-seq
(scripted, no model), so the browser walk-through can open their review cards with "Adjust" and the scRNA working
board. Each is written into the server's runs folder the way a finished run is, with its job.json."""

import json
import re
import time
import uuid

from benchanalyst import agent
from benchanalyst.agent import AgentConfig


class Scripted:
    """Replays a list of steps like the model would (see tests/conftest.py ScriptedClient)."""

    def __init__(self, steps):
        from types import SimpleNamespace
        self.steps, self.n = list(steps), 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, tools=None, **kw):
        from types import SimpleNamespace
        if tools is None:
            msg = SimpleNamespace(content='{"issues": []}', tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], usage=None)
        last = next((s for s in reversed(self.steps) if isinstance(s, list) and any(c == "finish" for c, _ in s)), None)
        step = self.steps[self.n] if self.n < len(self.steps) else (last or "nothing left")
        self.n += 1
        if callable(step):
            step = step(messages)
        if isinstance(step, str):
            msg = SimpleNamespace(content=step, tool_calls=None)
        else:
            msg = SimpleNamespace(content="", tool_calls=[
                SimpleNamespace(id=f"c{self.n}_{j}", function=SimpleNamespace(name=nm, arguments=json.dumps(a)))
                for j, (nm, a) in enumerate(step)])
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=900, completion_tokens=120))


def _ack(messages):
    res = messages[-1]["content"]
    try:
        keys = [f["key"] for f in json.loads(res).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = list(dict.fromkeys(re.findall(r'"severity": "(?:warn|block)".*?"key": "([^"]+)"', res)))
    return [("acknowledge", {"key": k, "handling": "reported with a caveat"}) for k in keys] or [("list_artifacts", {})]


def _ack_rest(messages):
    try:
        rest = json.loads(messages[-1]["content"]).get("remaining") or []
    except (json.JSONDecodeError, AttributeError):
        rest = []
    return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in rest] or [("list_artifacts", {})]


def plate_steps(review=False):
    return [
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"})],
        [("plate_dose_response", {"plate": "viability"})],
        *([[("review_plate", {"note": "CMP-C may not reach its bottom plateau; check the fit."})]] if review else []),
        [("plate_write_table", {"filename": "ic50.csv", "what": "ic50",
                                "columns": ["compound", "ic50", "ci_low", "ci_high", "hill", "status"]})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "CMP-A IC50 [[plate/viability/CMP-A/ic50]] ([[plate/viability/CMP-A/ic50_type]])."})]]


def qpcr_steps(conditions):
    return [
        [("qpcr_load", {})], [("qpcr_standard_curve", {})],
        [("record_conditions", {"conditions": conditions})],
        [("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "LPS raised IL6 [[qpcr/IL6/group/LPS/fold_change]]-fold."})]]


def blot_steps(labels):
    return [
        [("wb_load", {})],
        [("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8, "lane_labels": labels})],
        [("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"})],
        [("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_total_protein", {"blot": "blot1_TP", "target_blot": "blot1_pAKT"})],
        [("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_TP",
                           "loading": "total_protein", "control_lanes": [1]})],
        [("wb_write_table", {"filename": "ratios.csv", "what": "lanes"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "pAKT lane 3: [[wb/blot1_pAKT/lane3/pakt/normalized]] of control (total protein)."})]]


def transloc_steps(conds):
    return [
        [("record_conditions", {"conditions": conds})],
        [("ihc_load", {})], [("ihc_qc", {})], [("ihc_segment", {"channel": "DAPI"})],
        [("ihc_translocation", {"channel": "GFP"})],
        [("ihc_cell_intensities", {}), ("ihc_positive_combinations", {"markers": ["GFP"], "threshold": "auto_batch"})],
        [("ihc_zprime", {"readout": "GFP", "positive": ["B*"], "negative": ["A*"]})],
        [("ihc_summarize", {})],
        [("ihc_write_table", {"filename": "wells.csv", "what": "samples"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "Nuclear/cytoplasmic GFP ratio: [[ihc/sample/B01/gfp/nuc_cyto_ratio]] (positive "
                               "control) vs [[ihc/sample/A01/gfp/nuc_cyto_ratio]] (negative); Z' "
                               "[[ihc/zprime/gfp_nuc_cyto_ratio/zprime]]."})]]


def scrna_steps():
    """A finished scRNA-seq analysis (PBMC-like, control vs treated) for the scRNA working board."""
    from benchanalyst.synth_scrna import CELL_TYPES
    report = ("CD14 monocytes were [[scrna/s1/CD14_monocyte/pct_of_cells]] of s1 and "
              "[[scrna/s4/CD14_monocyte/pct_of_cells]] of s4; pseudobulk DE in CD14 monocytes found "
              "[[scrna/de/treated_vs_control/CD14_monocyte/n_sig]] genes (treated vs control); "
              "[[scrna/qc/n_cells_after_filter]] cells passed QC.")
    return [
        [("scrna_load", {"sample_sheet": "samples.csv"})],
        [("scrna_qc_summary", {"doublets": False})],
        [("scrna_filter", {"min_genes": 300, "max_pct_mito": 12})],
        [("scrna_process", {"n_hvg": 500, "n_pcs": 20, "resolution": 0.5, "umap": True})],
        [("scrna_markers", {"n": 6})],
        [("scrna_annotate", {"marker_sets": {t: v["markers"] for t, v in CELL_TYPES.items()}})],
        [("scrna_pseudobulk_de", {"cell_type": "CD14 monocyte", "group_key": "condition", "group_a": "control",
                                  "group_b": "treated"}),
         ("scrna_composition", {"group_key": "condition", "group_a": "control", "group_b": "treated"})],
        [("scrna_write_table", {"filename": "cell_labels.csv", "what": "cell_labels"}),
         ("scrna_write_table", {"filename": "proportions.csv", "what": "proportions"}),
         ("scrna_write_table", {"filename": "de_monocyte.csv", "what": "de"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": report})]]


def _finished(home, data_dir, title, steps):
    rid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    out = home / "runs" / rid
    out.mkdir(parents=True)
    meta = agent.analyze(data_dir, out, AgentConfig(max_turns=30, model="demo-scripted"), client=Scripted(steps))
    from benchanalyst import methods as methods_mod
    if meta.get("finished"):
        methods_mod.write_methods(out)
    (out / "job.json").write_text(json.dumps({"id": rid, "title": title, "status": "finished" if meta.get("finished")
                                              else "stopped", "started": time.time(), "data_dir": str(data_dir)}))
    time.sleep(1.1)
    return rid, meta


def seed(home, data):
    """Write the five finished demo analyses. Returns {title: (run id, finished)}."""
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_transloc import make_plate
    from benchanalyst.synth_westernblot import make_blot
    out = {}
    plates = data / "viability-plates"
    make_task(plates, seed=1, parts=("viability",))
    out["Viability IC50s"] = _finished(home, plates, "Viability IC50s", plate_steps())
    q = data / "qpcr-lps"
    info = make_run(q, seed=11, plant=("outlier_well",))
    conds = {s: {"treatment": g} for s, g in info["samples"].items()}
    out["LPS qPCR"] = _finished(home, q, "LPS qPCR", qpcr_steps(conds))
    b = data / "pakt-blot"
    truth = make_blot(b, seed=2, total_protein=True, tp_offset=10)
    out["pAKT blot, total protein"] = _finished(home, b, "pAKT blot, total protein", blot_steps(list(truth.label)))
    t = data / "fkhr-plate"
    tr = make_plate(t, seed=2, p_express=1.0).set_index("image")
    conds = {}
    for n, row in tr.iterrows():
        w = n.split("_")[0]
        conds[w] = {"compound": "inhibitor" if row.role == "dose" else "control",
                    "dose": row.dose if row.role == "dose" else (0 if row.role == "negative" else 1000)}
    out["FKHR translocation"] = _finished(home, t, "FKHR translocation", transloc_steps(conds))
    from benchanalyst.synth_scrna import make_dataset
    sc = data / "pbmc-scrna"
    make_dataset(sc, seed=6, n_cells=500)
    out["PBMC scRNA, treated vs control"] = _finished(home, sc, "PBMC scRNA, treated vs control", scrna_steps())
    return {k: (v[0], bool(v[1].get("finished"))) for k, v in out.items()}
