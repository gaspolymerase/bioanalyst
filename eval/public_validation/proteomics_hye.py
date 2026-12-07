"""Proteomics on mixed-proteome benchmarks (human / yeast / E. coli digests mixed at known ratios between two
conditions, LFQbench-style), from the search engines' protein tables only (no model, no agent):

For each data set the protein table is read by ProtSession (as a lab's file would be), filtered (contaminants, decoys,
only-by-site; >= 2 valid values in a group), log2-transformed and normalized ('auto': MaxLFQ values are left as they
are), and tested A vs B with limma-trend (no imputation; >= 2 observed values per group). Reported per species: the
median measured log2(A/B) against the expected one, the IQR, the median absolute error, and the share called at
FDR < 0.05 (and < 0.01); on the human proteins, whose amount is the same in A and B, that share is the false-positive
rate. A second run with down-shift imputation reports the hits that depend on imputed values.

    cd project && PYTHONPATH=. .venv/bin/python eval/public_validation/proteomics_hye.py

Data under OMICS_SCRATCH (default ~/Code/cs2680-scratch/public-omics)/hye/ (see eval/PUBLIC-VALIDATION.md, section
11, for the sources). Writes results/proteomics_hye.json.
"""

import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import proteomics  # noqa: E402

SCRATCH = Path(os.environ.get("OMICS_SCRATCH", Path.home() / "Code" / "cs2680-scratch" / "public-omics")) / "hye"

# (folder, file, {sample: condition} rule, expected log2(A/B) per species, description)
DATASETS = {
    "maxdia_sciex_tripletof": {
        "dir": "maxdia_PXD022589_SCIEX-HYE_library_mode", "file": "proteinGroups.txt",
        "groups": lambda s: "A" if s in ("08", "10", "12") else "B",       # SDRF of PXD002952: 008/010/012 = A
        "expected": {"human": 0.0, "yeast": 1.0, "ecoli": -2.0},             # A 65/30/5 %, B 65/15/20 % (H/Y/E)
        "what": "LFQbench HYE124 (Navarro et al. 2016, PXD002952), SCIEX TripleTOF 6600, 64 variable windows, "
                "3 + 3 runs; MaxDIA library mode (Sinitcyn et al. 2021, PXD022589), MaxQuant proteinGroups.txt, "
                "LFQ intensity"},
    "maxdia_timstof_diapasef": {
        "dir": "maxdia_PXD022589_TIMS-HYE_library_mode", "file": "proteinGroups.txt",
        "groups": lambda s: "A" if s.startswith("A_") else "B",
        "expected": {"human": 0.0, "yeast": 1.0, "ecoli": -2.0},
        "what": "HYE A/B on timsTOF Pro diaPASEF, 3 + 3 runs; MaxDIA library mode (PXD022589), proteinGroups.txt, "
                "LFQ intensity"},
    "diann_exploris480": {
        "dir": "diann_PXD068065_CQE_Exploris480", "file": "HYE_with_normalisation_report.pg_matrix.tsv",
        # run names HYE_<human>_<yeast>_<E. coli> %: 70_20_10 (A) vs 70_10_20 (B), 5 + 5 runs; the other mixes unused
        "groups": lambda s: "A" if "HYE_70_20_10" in s or "HYE_70_20_100" in s else (
            "B" if "HYE_70_10_20" in s else None),
        "expected": {"human": 0.0, "yeast": 1.0, "ecoli": -1.0},
        "what": "HYE mixes on an Orbitrap Exploris 480 (PRIDE PXD068065), DIA-NN report.pg_matrix.tsv (MaxLFQ, "
                "normalisation on), 70/20/10 vs 70/10/20 % human/yeast/E. coli, 5 + 5 runs"},
}


def run(name, cfg, imputation="none"):
    d = SCRATCH / cfg["dir"]
    tmp = d / f"_run_{imputation}"
    s = proteomics.ProtSession(ArtifactStore(tmp))
    r0 = proteomics.read_protein_table(d / cfg["file"], quantity=cfg.get("quantity"))
    samples = list(r0["intensities"].columns)
    sheet = pd.DataFrame({"sample": samples, "condition": [cfg["groups"](x) for x in samples]})
    sheet.to_csv(d / "_sheet.csv", index=False)
    ld = s.load(cfg["file"], resolve=lambda n: d / n, quantity=cfg.get("quantity"), sample_sheet="_sheet.csv")
    f = s.filter(group_field="condition")
    p = s.process()
    m = s.missingness(group_field="condition")
    s.impute(imputation)
    res = s.de("condition", contrasts="A - B", levels=["B", "A"])
    t = s.de_runs["A_vs_B"]["table"]
    out = {"what": cfg["what"], "quantity": ld["quantity"], "samples": dict(zip(sheet["sample"], sheet["condition"])),
           "protein_groups": ld["protein_groups"], "kept": f["kept"], "normalization": p["normalization"],
           "missing_pct": m["missing_pct"], "missing_rho": m["spearman_rho"], "imputation": imputation,
           "tested": res["contrasts"][0]["n_tested"], "n_sig": res["contrasts"][0]["n_sig_fdr"],
           "species_in_table": ld.get("species"), "findings": [x["code"] for x in ld["findings"]],
           "per_species_fdr005": proteomics.species_ratios(t, cfg["expected"], fdr=0.05),
           "per_species_fdr001": {k: v["called_pct"] for k, v in
                                  proteomics.species_ratios(t, cfg["expected"], fdr=0.01).items()},
           "per_species_fdr005_lfc05": {k: v["called_pct"] for k, v in
                                        proteomics.species_ratios(t, cfg["expected"], fdr=0.05,
                                                                  min_abs_lfc=0.5).items()}}
    if imputation != "none":
        out["imputation_dependent"] = res["contrasts"][0]["imputation_dependent"]
        dep = t[t.get("depends_on_imputation", False) == True]  # noqa: E712
        out["imputation_dependent_by_species"] = dep["species"].value_counts().to_dict() if len(dep) else {}
    sp = out["per_species_fdr005"]
    called = t[t["fdr"] < 0.05]
    wrong_dir = called[((called["species"] == "yeast") & (called["log2fc"] < 0))
                       | ((called["species"] == "ecoli") & (called["log2fc"] > 0))]
    out["called_human"] = int((called["species"] == "human").sum())
    out["called_total"] = int(len(called))
    out["called_wrong_direction"] = int(len(wrong_dir))
    out["observed_fdp"] = round((out["called_human"] + len(wrong_dir)) / max(len(called), 1), 4)
    c2 = called[called["log2fc"].abs() > 0.5]
    w2 = wrong_dir[wrong_dir["log2fc"].abs() > 0.5]
    out["observed_fdp_lfc05"] = round((int((c2["species"] == "human").sum()) + len(w2)) / max(len(c2), 1), 4)
    out["summary"] = {k: (v["median_log2fc"], v["expected_log2fc"], v["called_pct"]) for k, v in sp.items()}
    return out


def main():
    report = {}
    for name, cfg in DATASETS.items():
        if not (SCRATCH / cfg["dir"] / cfg["file"]).exists():
            report[name] = {"skipped": f"{cfg['dir']}/{cfg['file']} not found"}
            continue
        report[name] = {"no_imputation": run(name, cfg), "downshift": run(name, cfg, "downshift")}
    save("proteomics_hye", obj=report)
    print(json.dumps({k: ({i: {x: v[i][x] for x in ("kept", "tested", "n_sig", "summary", "called_human",
                                                   "observed_fdp", "observed_fdp_lfc05", "per_species_fdr005_lfc05")}
                           for i in v} if "skipped" not in v else v) for k, v in report.items()}, indent=1,
                     default=str))


if __name__ == "__main__":
    main()
