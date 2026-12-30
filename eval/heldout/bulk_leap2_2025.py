"""HELD-OUT bulk RNA-seq task: insulin response of HepG2-IGF1R-KO cells (Cell Reports Medicine 2025).

Paper:  Regulation of LEAP2 by insulin and glucagon in mice and humans. Cell Rep Med 2025;6(4):101996 (PMC11970398,
        CC BY). DOI 10.1016/j.xcrm.2025.101996.
Data:   the paper's own supplements on the PMC open-access bucket (pmc-oa-opendata.s3.amazonaws.com/PMC11970398.1/):
        mmc2.csv = Table S1, "Raw bulk RNA sequencing counts from HepG2-IGFR-KO cells" (Ensembl gene x 36 libraries;
        near-integer expected counts), mmc3.csv = Table S2, the sample information file (condition, passage `bio_rep`
        p27/p28/p30, technical repeat A/B/C). Four conditions x 3 passages x 3 technical repeats; the paper's contrast is
        normal medium + 3 nM insulin for 18 h vs normal medium untreated (9 vs 9 libraries).
Paper numbers (Results, section on Figure 6C-E, and STAR Methods "Bulk RNA sequencing ... DEseq2 ... adjusted p-value
        cutoff 0.05, log2 fold change cutoff 0"):
          "8,438 genes were significantly differentially expressed (Figure 6D)"
          "HepG2-IGF1R-KO cells had significantly decreased LEAP2 mRNA expression (log2FC = -0.7933) after 3 nM human
           insulin stimulation (Figure 6E)", p < 0.0001 (Figure 6E legend).

Compared (3 quantities; tolerances fixed before running the module):
  1. LEAP2 (ENSG00000164406) log2 fold change insulin vs untreated: |got - (-0.7933)| <= 0.15;
  2. LEAP2 called significant and down: adjusted p (FDR) < 0.05 and log2FC < 0 (paper: p < 0.0001);
  3. number of genes with FDR < 0.05 in the insulin vs untreated (normal medium) contrast: within 20% of 8,438.
Accuracy = fraction of the 3 that are ok; a missing de_results.csv scores 0.

Module run: BulkSession on the 36 libraries with the sample sheet, filter (module default) by condition, normalize
with median of ratios (DESeq2's method, as in the paper), de(method="nb_glm") on the four conditions with the contrast
insulin-normal vs untreated-normal (libraries treated as replicates, as the paper's 9-vs-9 analysis did).

Caveats: the 9 libraries per condition are 3 passages x 3 technical repeats; the paper treats all 9 as replicates.
An analysis that collapses technical repeats (3 vs 3) is defensible and finds fewer genes, so quantity 3 partly
measures agreement with the paper's unit of replication. Counts are expected counts (not integers).

    PYTHONPATH=. .venv/bin/python eval/heldout/bulk_leap2_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import shutil
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, fetch_pmc, num, read_out, save  # noqa: E402

TASK = "bulk_leap2_2025"
PMCID = "PMC11970398.1"
PAPER = "Regulation of LEAP2 by insulin and glucagon in mice and humans. Cell Rep Med 2025;6:101996"
DOI = "10.1016/j.xcrm.2025.101996"
RAW, TASKD, MODD = dirs(TASK)
LEAP2 = "ENSG00000164406"
REF = {"leap2_log2fc": -0.7933, "n_deg": 8438}
TOL = {"lfc": 0.15, "n_rel": 0.20}
SRC = "Cell Rep Med 2025;6:101996, Results (Figure 6C-E) and STAR Methods"
COND = {"HepG2-IGF1R-KO_IGF1R-KO_normal-media_untreated_72hr": "normal_untreated",
        "HepG2-IGF1R-KO_IGF1R-KO_normal-media_human-insulin-stimulation_72hr": "normal_insulin",
        "HepG2-IGF1R-KO_IGF1R-KO_insulin-resistant-media_untreated_72hr": "resistant_untreated",
        "HepG2-IGF1R-KO_IGF1R-KO_insulin-resistant-media_human-insulin-stimulation_72hr": "resistant_insulin"}

SHEET = """# Bulk RNA-seq analysis task: insulin response of a human hepatocyte cell line

HepG2 cells with an IGF1R knockout (HepG2-IGF1R-KO, to make insulin act through the insulin receptor as in human
hepatocytes) were grown either in normal medium (DMEM, 10% FBS) or in an insulin-resistance medium (1 nM insulin,
0.5 mM palmitic/linoleic/oleic acids, 20 mM glucose for 72 h). Cells were then left untreated or stimulated with 3 nM
human insulin for 18 h. Poly-A RNA-seq, 2 x 150 bp, GRCh37.

Files:
- `counts.csv`: gene x library table of read counts from the sequencing provider's pipeline (first column `gene_ID`,
  Ensembl gene IDs; one column per library);
- `samples.csv`: one row per library: `sample` (matches the count columns), `condition` (`normal_untreated`,
  `normal_insulin`, `resistant_untreated`, `resistant_insulin`), `medium`, `insulin`, `passage` (cell passage of the
  independent experiment: p27, p28, p30), `tech_rep` (technical repeat well A, B or C within that experiment).

Question: which genes change with insulin stimulation in normal medium (normal_insulin vs normal_untreated; untreated
is the reference)? In particular, does insulin change LEAP2 (ENSG00000164406) expression, by how much, and how many
genes change in total at an adjusted p-value below 0.05?

Write:
- `de_results.csv` with columns `gene,log2fc,pvalue,fdr` for the contrast normal_insulin vs normal_untreated (one row
  per tested gene, Ensembl ID in `gene`; log2fc > 0 = higher with insulin);
- `de_summary.csv` with columns `contrast,n_tested,n_fdr05,n_up,n_down` (one row, contrast `normal_insulin_vs_normal_untreated`;
  counts at FDR < 0.05).
Say which unit you treated as the replicate and why.
"""


def fetch():
    fetch_pmc(PMCID, ["mmc2.csv", "mmc3.csv", f"{PMCID}.txt"], RAW)
    print("fetched", RAW)


def build():
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    C = pd.read_csv(RAW / "mmc2.csv")
    C.to_csv(TASKD / "counts.csv", index=False)
    s = pd.read_csv(RAW / "mmc3.csv")
    out = pd.DataFrame({"sample": s["NN_sample_ID"], "condition": s["condition"].map(COND)})
    out["medium"] = out["condition"].str.split("_").str[0].map({"normal": "normal medium",
                                                                 "resistant": "insulin-resistance medium"})
    out["insulin"] = out["condition"].str.endswith("_insulin").map({True: "3 nM insulin 18 h", False: "none"})
    out["passage"], out["tech_rep"] = s["bio_rep"], s["tech_rep"]
    assert out["condition"].notna().all() and set(out["sample"]) <= set(C.columns)
    out.to_csv(TASKD / "samples.csv", index=False)
    (TASKD / "task.md").write_text(SHEET)
    print("build:", TASKD, C.shape, out.condition.value_counts().to_dict())


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import bulkrna
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    s = bulkrna.BulkSession(ArtifactStore(MODD / "store"))
    ld = s.load(["counts.csv"], resolve=lambda n: TASKD / n, sample_sheet="samples.csv", organism="human")
    s.filter(group_field="condition")
    s.normalize(method="median_ratio")
    levels = ["normal_untreated", "normal_insulin", "resistant_untreated", "resistant_insulin"]
    s.de("condition", contrasts=["normal_insulin - normal_untreated"], levels=levels, method="nb_glm")
    key = next(k for k, v in s.de_runs.items() if v.get("b") == "normal_insulin" and v.get("a") == "normal_untreated")
    tb = s.de_runs[key]["table"]
    de = pd.DataFrame({"gene": tb["feature"], "log2fc": tb["log2fc"], "pvalue": tb["p"], "fdr": tb["fdr"]})
    de.to_csv(MODD / "de_results.csv", index=False)
    sig = de[de.fdr < 0.05]
    pd.DataFrame([{"contrast": "normal_insulin_vs_normal_untreated", "n_tested": int(de.pvalue.notna().sum()),
                   "n_fdr05": len(sig), "n_up": int((sig.log2fc > 0).sum()), "n_down": int((sig.log2fc < 0).sum())}]
                 ).to_csv(MODD / "de_summary.csv", index=False)
    (MODD / "module_notes.txt").write_text(f"load findings: {[f['code'] for f in ld['findings']]}\n"
                                           f"method: {s.ops[-1].get('method')}\n")
    return score(MODD, "module")


def score(run, label="run"):
    run = Path(run)
    de, summ = read_out(run, "de_results.csv"), read_out(run, "de_summary.csv")
    q = []
    lfc = fdr = None
    n = None
    if de is not None:
        c = cols(de)
        gcol = c.get("gene") or c.get("gene_id") or c.get("feature") or de.columns[0]
        g = de[gcol].astype(str).str.split(".").str[0]
        hit = de[(g == LEAP2) | (de[gcol].astype(str).str.upper() == "LEAP2")]
        if len(hit):
            lfc = num(hit.iloc[0].get(c.get("log2fc") or c.get("log2foldchange")))
            fdr = num(hit.iloc[0].get(c.get("fdr") or c.get("padj") or c.get("adj_p")))
        fc = c.get("fdr") or c.get("padj")
        if fc is not None:
            n = int((pd.to_numeric(de[fc], errors="coerce") < 0.05).sum())
    if summ is not None and len(summ):
        c = cols(summ)
        if c.get("n_fdr05") is not None and num(summ.iloc[0][c["n_fdr05"]]) is not None:
            n = int(num(summ.iloc[0][c["n_fdr05"]]))
    q.append({"quantity": "LEAP2 log2FC insulin vs untreated", "reference": REF["leap2_log2fc"], "got": lfc,
              "ok": lfc is not None and abs(lfc - REF["leap2_log2fc"]) <= TOL["lfc"], "source": SRC})
    q.append({"quantity": "LEAP2 significant (FDR < 0.05) and down", "reference": "FDR < 0.05, down (p < 0.0001)",
              "got": None if fdr is None else {"fdr": fdr, "log2fc": lfc},
              "ok": fdr is not None and fdr < 0.05 and lfc is not None and lfc < 0, "source": SRC})
    q.append({"quantity": "genes with FDR < 0.05 (normal medium, insulin vs untreated)", "reference": REF["n_deg"],
              "got": n, "ok": n is not None and abs(n - REF["n_deg"]) <= TOL["n_rel"] * REF["n_deg"], "source": SRC})
    acc = sum(x["ok"] for x in q) / len(q)
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025, "assay": "bulk RNA-seq (DE)",
                              "label": label, "accuracy": round(acc, 4), "quantities": q,
                              "notes": "Paper: DESeq2 on 9 vs 9 libraries (3 passages x 3 technical repeats)."})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "score":
        score(a.run, a.label)
    else:
        {"fetch": fetch, "build": build, "module": module}[a.cmd]()


if __name__ == "__main__":
    main()
