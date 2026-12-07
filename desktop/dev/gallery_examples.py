"""Build the bundled community gallery (project/gallery/): four example workflow packages made from the demo server's
analyses (the same synthetic data and scripted steps, run through the real tools; no model) and their index.json.

    .venv/bin/python desktop/dev/gallery_examples.py            # writes project/gallery/*.bawf and index.json

Each workflow is saved from its finished analysis as the lab would (Save as workflow), then exported with the same
sanitizing as "Download for sharing…" (sample names replaced, no paths, no history), author "BenchAnalyst examples",
license CC-BY-4.0. A validation record is added only where one is written up: the qPCR module's ΔΔCt on the
published Ct tables (eval/PUBLIC-VALIDATION.md §1) and the agent on the same data (eval/PUBLIC-AGENT.md). The flow,
ELISA and IHC examples say "not validated": no public-data check of those modules is written up there.
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

import demo_assays  # noqa: E402
import demo_server as D  # noqa: E402
from benchanalyst import workflow_pkg as pkg  # noqa: E402
from benchanalyst import workflows as wf_mod  # noqa: E402
from benchanalyst.web import create_app  # noqa: E402

AUTHOR = "BenchAnalyst examples"
LICENSE = "CC-BY-4.0"

# written up in eval/PUBLIC-VALIDATION.md (section 1, 2026-11-23) and eval/PUBLIC-AGENT.md (final round, 2026-11-25);
# tests/test_workflow_pkg.py checks that every number below is in the document each record cites
QPCR_VALIDATION = [
    {"dataset": "pcr package extdata ct1.csv: Livak & Schmittgen 2001 (Methods 25:402-408), c-myc / GAPDH, kidney vs brain",
     "check": "ddCt and fold change from the qPCR module (relative expression, Livak), run directly on the published Ct "
              "table, parameters fixed before comparing",
     "result": "ddCt -2.495 and fold change 5.637 (range 5.28-6.02) vs published -2.50 and 5.6 (5.3-6.0)",
     "date": "2026-11-23", "source": "eval/PUBLIC-VALIDATION.md, section 1",
     "scope": "the qPCR module's ddCt computation this workflow's steps call, not this workflow end to end"},
    {"dataset": "pcr package extdata ct4_raw.tsv: Yuan et al. 2006 (BMC Bioinformatics 7:85) Table 1, MT7 / ubiquitin, "
                "treated vs control",
     "check": "ddCt and its 95% CI from the qPCR module (two groups, Welch's t-test on dCt)",
     "result": "ddCt -0.6848, 95% CI (-0.9561, -0.4136) vs published -0.6848, (-0.955, -0.4147)",
     "date": "2026-11-23", "source": "eval/PUBLIC-VALIDATION.md, section 1",
     "scope": "the qPCR module's ddCt computation this workflow's steps call, not this workflow end to end"},
    {"dataset": "pcr package extdata ct1.csv: Livak & Schmittgen 2001, c-myc / GAPDH, kidney vs brain",
     "check": "the whole agent (Qwen3.6-35B-A3B, batch mode, seeds 1001 and 1002) from the Ct table to the reported fold "
              "change",
     "result": "both seeds finished: fold 5.67 (5.09-6.32), ddCt -2.504 vs published 5.6 (5.3-6.0), -2.50",
     "date": "2026-11-25", "source": "eval/PUBLIC-AGENT.md, final round",
     "scope": "the agent with the qPCR tools on that sheet, not this workflow's steps"},
    {"dataset": "pcr package extdata ct4_raw.tsv: Yuan et al. 2006, MT7 / ubiquitin, treated vs control",
     "check": "the whole agent (Qwen3.6-35B-A3B, batch mode, seeds 1001 and 1002)",
     "result": "both seeds finished: ddCt -0.6848, p 3.4e-5 vs published -0.6848, p < 0.0001",
     "date": "2026-11-25", "source": "eval/PUBLIC-AGENT.md, final round",
     "scope": "the agent with the qPCR tools on that sheet, not this workflow's steps"},
]


def ihc_steps():
    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res.get("open_findings", [])] or [("list_artifacts", {"prefix": "ihc/sample"})]
    report = ("Nuclei were segmented on hematoxylin and called positive on DAB. Donor D01 had "
              "[[ihc/sample/D01/dab_pos/pct_of_nuclei]] positive nuclei and DAB covered [[ihc/sample/D01/dab/area_pct]] "
              "of the tissue; D02 [[ihc/sample/D02/dab_pos/pct_of_nuclei]], D03 [[ihc/sample/D03/dab_pos/pct_of_nuclei]].")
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
        [("verify", {})],
        ack_all,
        demo_assays._ack_rest,
        [("finish", {"report": report})],
    ]


EXAMPLES = [
    {"file": "flow-gating-live-t-cells.bawf", "name": "Flow: live T cells (PI, then CD3)",
     "description": "Dead cells gated out on PI, T cells on CD3 inside live cells, each cut at the deepest density valley "
                    "of each sample (or a fixed value you set); reports T cells as % of live per sample. Panel: CD3 "
                    "FITC, CD19 PE, PI.",
     "question": "Do T-cell percentages differ between the groups?", "validation": []},
    {"file": "elisa-4pl-quantification.bawf", "name": "ELISA: 4PL quantification with LLOQ/ULOQ",
     "description": "Four-parameter logistic fit of the standards; the quantifiable range from standard recovery and the "
                    "precision profile; samples outside it reported as <LLOQ or >ULOQ instead of extrapolated; replicate "
                    "CV checked per sample.", "question": None, "validation": [],
     # the recorded step lists the dilution of every well (473 characters): reworded in the editor before sharing
     "steps": lambda st: [{"from": 0, "text": "ELISA plate: 4PL fit of the standards (from the sheet's standard curve), "
                                              "each sample at its dilution from the sheet, units pg/mL; quantifiable "
                                              "range from standard recovery and the precision profile"}]},
    {"file": "qpcr-ddcq-two-reference-genes.bawf", "name": "qPCR: ΔΔCq against two reference genes",
     "description": "Standard-curve efficiency per gene, then relative expression (Livak ΔΔCq; Pfaffl when an "
                    "efficiency is out of range) against the geometric mean of GAPDH and ACTB, relative to the vehicle "
                    "group; group statistics on ΔCq; NTC and replicate checks.",
     "question": "How much does the treatment change each target gene?", "validation": QPCR_VALIDATION},
    {"file": "ihc-dab-positive-cells.bawf", "name": "IHC: DAB positive-cell counting",
     "description": "Image QC, hematoxylin/DAB colour deconvolution, nuclei segmentation (7.5 µm nuclei), DAB-positive "
                    "nuclei at an automatic threshold and the DAB-stained area; per-image and per-sample tables "
                    "(densities need the pixel size).", "question": None, "validation": [],
     # writing the tables summarized the samples a second time: that repeated step is left out in the editor
     "steps": lambda st: [{"from": i} for i, s in enumerate(st) if not (s.startswith("ihc summarize") and i > 0
                                                                          and st[i - 1] == s)]},
]


def run_examples(home, data):
    """The four finished analyses (scripted, no model), as the demo server makes them. -> {file: run id}."""
    from benchanalyst.synth_elisa import make_plate
    from benchanalyst.synth_ihc import make_images
    from benchanalyst.synth_qpcr import make_run
    out = {}
    blood = data / "blood"
    D.write_flow(blood, {"m3": .25, "m5": .5, "m6": .45}, D.FLOW_SHEET.format(
        title="T cells in Ifng knockout blood, cohort 2", n=3, samples="m3, m5, m6",
        conds="m3 knockout (re-bled); m5, m6 wild type"), seed=5)
    conds = {"m3": {"genotype": "KO", "subject": "m3"}, "m5": {"genotype": "WT", "subject": "m5"},
             "m6": {"genotype": "WT", "subject": "m6"}}
    out["flow-gating-live-t-cells.bawf"] = demo_assays._finished(home, blood, "Ifng KO cohort 2", D.flow_steps(
        ["m3", "m5", "m6"], D.FLOW_REPORT_B, conditions=conds))[0]
    e = data / "elisa"
    make_plate(e, seed=7, plant=("bad_replicate",), dilution=2)
    (e / "task.md").unlink(missing_ok=True)
    (e / "experiment.md").write_text(D.ELISA_SHEET)
    out["elisa-4pl-quantification.bawf"] = demo_assays._finished(home, e, "IL-6 serum ELISA, plate 3", D.elisa_steps())[0]
    q = data / "qpcr-lps"
    info = make_run(q, seed=11, plant=("outlier_well",))
    qc = {s: {"treatment": g} for s, g in info["samples"].items()}
    out["qpcr-ddcq-two-reference-genes.bawf"] = demo_assays._finished(home, q, "LPS qPCR", demo_assays.qpcr_steps(qc))[0]
    ih = data / "ihc"
    make_images(ih, seed=3, n_images=6)
    out["ihc-dab-positive-cells.bawf"] = demo_assays._finished(home, ih, "NeuN DAB positive cells", ihc_steps())[0]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "gallery"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="ba-gallery-"))
    home, data = tmp / "home", tmp / "data"
    (home / "runs").mkdir(parents=True)
    runs = run_examples(home, data)
    c = TestClient(create_app(home))
    # the flow example keeps a figure page (the lab's look), as a workflow saved after editing figures does
    rid = runs["flow-gating-live-t-cells.bawf"]
    ed = c.get(f"/api/runs/{rid}/figure-editor").json()["edits"]
    c.put(f"/api/runs/{rid}/figure-edits", json={"edits": {**ed, "palette": "muted", "preset": "nature"},
                                                 "summary": "the lab's look"})
    index = []
    for p in out.glob(f"*{pkg.SUFFIX}"):
        p.unlink()
    for ex in EXAMPLES:
        rid = runs[ex["file"]]
        r = c.post("/api/workflows", json={"run": rid, "name": ex["name"], "description": ex["description"]})
        assert r.status_code == 200, r.text
        slug = r.json()["slug"]
        changes = {"question": ex["question"]} if ex["question"] else {}
        if ex.get("steps"):
            changes["steps"] = ex["steps"](r.json()["steps"])
        if changes:
            r = c.put(f"/api/workflows/{slug}", json={"changes": changes})
            assert r.status_code == 200, r.text
        wf = wf_mod.Workflows(home).get(slug)
        data_, rep = pkg.build_package(wf, author=AUTHOR, license=LICENSE, validation=ex["validation"],
                                       run_dir=wf["source"]["run_dir"])
        res = pkg.inspect_package(data_, ex["file"])
        assert not res["refusals"], (ex["file"], res["refusals"])
        (out / ex["file"]).write_bytes(data_)
        sha = hashlib.sha256(data_).hexdigest()
        m = rep["manifest"]
        index.append({"name": m["name"], "description": m["description"], "assays": m["assays"], "author": m["author"],
                      "license": m["license"], "url": ex["file"], "sha256": sha,
                      "validation": m["validation"] or "not validated"})
        print(f"{ex['file']}: {len(data_) // 1024} KB, {m['steps']} steps, ops {', '.join(m['ops'])}; removed: "
              + "; ".join(f"{x['what']} ({x['detail']})" for x in rep["removed"]), flush=True)
        if res["warnings"]:
            print("  warnings:", [w["reasons"] for w in res["warnings"]], flush=True)
    (out / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"wrote {len(index)} packages and index.json to {out}")


if __name__ == "__main__":
    main()
