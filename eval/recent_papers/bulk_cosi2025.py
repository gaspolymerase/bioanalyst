"""Bulk RNA-seq on a recent paper: Fusobacterium transcriptomes after an antisense peptide-PNA (no model, no agent).

Paper: Cosi V, Jung J, Popella L, Ghosh C, Barquist L, Vogel J et al. "An antisense oligomer conjugate with
unpredicted bactericidal activity against Fusobacterium nucleatum." mBio 2025 (doi 10.1128/mbio.00524-25; preprint
bioRxiv 10.1101/2025.02.12.637808). RNA-seq of F. nucleatum subsp. nucleatum ATCC 23726 (FNN23, sensitive) and
F. nucleatum subsp. vincentii (FNV, resistant) treated with the CPP-PNA FUS79 (files: "PNA79"), its scrambled
control PNAscr, or water, at 30 min and 16 h, 3 replicates each (36 libraries; GEO GSE284320).

Data: the authors' featureCounts tables in the paper's code repository (MIT licence),
https://github.com/jakobjung/fuso_PNA_rnaseq (data/rna_align/counttable_fnn23.txt, counttable_fnv.txt; fetched via
codeload.github.com). The repository also holds the authors' edgeR result tables (analysis/DE_raw_data/*.xlsx, made by
scripts/fuso_rnaseq.R: filterByExpr, TMM, estimateDisp(robust), glmQLFit(robust), glmQLFTest, BH FDR; design
~0 + group with the six treatment x time groups of a strain).

Compared (12 contrasts: per strain and time point, PNA79 vs H2O, PNA79 vs PNAscr, PNAscr vs H2O):
- genes called at the paper's threshold (|log2 FC| > 1.5 and FDR <= 0.01; Results, quoted from the preprint/mBio
  text: "log2 fold change < -1.5 or > 1.5 with an adjusted false discovery rate of <= 0.01"), up and down, against the
  authors' tables; the paper's text values: FNN23 16 h FUS79 vs PNAscr = 82 differentially expressed transcripts
  (16 up / 66 down in the authors' table), FNV 16 h FUS79 vs PNAscr: no transcript up, FNN23 30 min FUS79 vs PNAscr:
  no significant change;
- per contrast, the F1 of the signed calls (up / down) against the authors' calls (empty vs empty = 1), and the
  Pearson r and median |difference| of log2 FC over genes in both tables.

Accuracy = mean over the 12 contrasts of the signed-call F1 at the paper's threshold. A missing de_results.csv = 0.

    PYTHONPATH=. .venv/bin/python eval/recent_papers/bulk_cosi2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import io
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.request
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "bulk_cosi2025"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RP = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = RP / "raw" / TASK, RP / "tasks" / TASK, RP / "module" / TASK
REPO = "jakobjung/fuso_PNA_rnaseq"
URL = f"https://codeload.github.com/{REPO}/tar.gz/HEAD"
PAPER = ("Cosi V et al. An antisense oligomer conjugate with unpredicted bactericidal activity against Fusobacterium "
         "nucleatum. mBio 2025")
DOI = "10.1128/mbio.00524-25"
FILES = {"FNN23": "counttable_fnn23.txt", "FNV": "counttable_fnv.txt"}
LFC, FDR = 1.5, 0.01
CONTRASTS = [(b, a, t) for t in ("30m", "16h") for b, a in (("PNA79", "H2O"), ("PNA79", "PNAscr"), ("PNAscr", "H2O"))]
# author tables in the repo: <b>_<t>_vs_<a>_<t>_DE_result_<FNN|FNV>_<30|16h>.xlsx
PAPER_TEXT = [  # the paper's own statements (bioRxiv/mBio Results), checked against the run's calls
    {"strain": "FNN23", "contrast": "PNA79_16h_vs_PNAscr_16h", "what": "total", "value": 82,
     "source": "Results: 'a total of 82 differentially expressed transcripts' (FNN23, FUS79 vs PNAscr, 16 h)"},
    {"strain": "FNV", "contrast": "PNA79_16h_vs_PNAscr_16h", "what": "up", "value": 0,
     "source": "Results: 'FNV displays no significantly upregulated transcripts upon FUS79 treatment compared with "
               "the PNAscr after 16 h'"},
    {"strain": "FNN23", "contrast": "PNA79_30m_vs_PNAscr_30m", "what": "total", "value": 0,
     "source": "Results: 'FUS79 and PNAscr do not induce significant changes (log2 fold change < -1.5 or > 1.5 with an "
               "adjusted false discovery rate of <= 0.01) after 30 min in FNN23'"},
]


def cname(b, a, t):
    return f"{b}_{t}_vs_{a}_{t}"


# ------------------------------------------------------------------------------------------------ fetch / build
def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    need = list(FILES.values())
    if all((RAW / f).exists() for f in need) and (RAW / "author_de").exists():
        print(json.dumps({"fetched": str(RAW), "cached": True}))
        return
    req = urllib.request.Request(URL, headers={"User-Agent": "bioanalyst-eval"})
    data = urllib.request.urlopen(req, timeout=600).read()
    (RAW / "author_de").mkdir(exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        for m in t.getmembers():
            n = m.name.split("/", 1)[-1]
            if n in (f"data/rna_align/{f}" for f in need) or n in ("LICENSE", "scripts/fuso_rnaseq.R",
                                                                   "data/rna_align/counttable_fnn23.txt.summary",
                                                                   "data/rna_align/counttable_fnv.txt.summary"):
                (RAW / Path(n).name).write_bytes(t.extractfile(m).read())
            elif n.startswith("analysis/DE_raw_data/") and n.endswith(".xlsx"):
                (RAW / "author_de" / Path(n).name).write_bytes(t.extractfile(m).read())
    print(json.dumps({"fetched": sorted(p.name for p in RAW.iterdir()),
                      "author_tables": len(list((RAW / "author_de").glob("*.xlsx")))}))


def _samples(path, strain):
    with open(path) as fh:
        fh.readline()
        head = fh.readline().rstrip("\n").split("\t")
    rows = []
    for c in head[6:]:
        f = Path(c).name
        m = re.search(r"_(H2O|PNA79|PNAscr)_(30_min|16_h)_([ABC])\.fq\.gz\.bam$", f)
        tr, tm, rep = m.group(1), m.group(2), m.group(3)
        rows.append({"bam_file": f, "strain": strain, "treatment": tr, "time": tm.replace("_", " "), "replicate": rep})
    return rows


def build():
    TASKD.mkdir(parents=True, exist_ok=True)
    rows = []
    for strain, f in FILES.items():
        shutil.copy2(RAW / f, TASKD / f)
        if (RAW / f"{f}.summary").exists():
            shutil.copy2(RAW / f"{f}.summary", TASKD / f"{f}.summary")
        rows += _samples(RAW / f, strain)
    pd.DataFrame(rows).to_csv(TASKD / "samples.csv", index=False)
    (TASKD / "task.md").write_text(SHEET)
    print(json.dumps({"task": str(TASKD), "files": sorted(p.name for p in TASKD.iterdir()), "samples": len(rows)}))


SHEET = """# Bulk RNA-seq analysis task (bacterial transcriptome response to a peptide-PNA conjugate)

Two featureCounts tables (featureCounts 2.0.3, reads on CDS and ncRNA features, one column per BAM file):
- `counttable_fnn23.txt`: *Fusobacterium nucleatum* subsp. *nucleatum* ATCC 23726 (strain FNN23), 18 libraries;
- `counttable_fnv.txt`: *F. nucleatum* subsp. *vincentii* (strain FNV), 18 libraries.
The `.summary` files are featureCounts' assignment summaries. `samples.csv` maps each BAM column (`bam_file`) to
`strain`, `treatment` and `time`. Treatments: `PNA79` (a cell-penetrating peptide-PNA conjugate), `PNAscr` (the
same peptide with a scrambled PNA sequence) and `H2O` (water, untreated); times: 30 min and 16 h after treatment;
3 biological replicates (A-C) per strain, treatment and time. Each strain was mapped to its own genome, so analyse
the strains separately (gene IDs differ); within a strain, the six treatment x time groups were sequenced together.

For each strain and each time point, test three contrasts: PNA79 vs H2O, PNA79 vs PNAscr and PNAscr vs H2O
(log2 fold change = first named vs second named). Name the contrasts `<b>_<time>_vs_<a>_<time>` with time `30m` or
`16h`, e.g. `PNA79_16h_vs_PNAscr_16h`.

Write `de_results.csv` with columns `strain,contrast,gene,log2fc,pvalue,fdr` (one row per strain, contrast and gene
tested; strain = FNN23 or FNV; gene = the featureCounts Geneid; fdr = Benjamini-Hochberg within the contrast) and
`summary.csv` with columns `strain,contrast,genes_tested,up,down`, where up / down count the genes with
|log2 fold change| > 1.5 and FDR <= 0.01. Explain the QC of the libraries, the model, and what responds to PNA79
in each strain.
"""


# ------------------------------------------------------------------------------------------------------ module
def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import bulkrna
    from benchanalyst.assays.omics_detect import featurecounts_sample
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    sheet = pd.read_csv(TASKD / "samples.csv")
    out, notes, info = [], [], {}
    for strain, f in FILES.items():
        sh = sheet[sheet.strain == strain].copy()
        tcode = {"30 min": "30m", "16 h": "16h"}
        sh["group"] = sh.treatment + "_" + sh.time.map(tcode)
        # the session names samples after the BAM file (featurecounts_sample); the sheet is keyed the same way
        sh["sample"] = sh.bam_file.map(featurecounts_sample)
        sh[["sample", "group", "treatment", "time", "replicate"]].to_csv(MODD / f"_sheet_{strain}.csv", index=False)
        s = bulkrna.BulkSession(ArtifactStore(MODD / f"_store_{strain}"))

        def resolve(n, strain=strain):
            return TASKD / n if (TASKD / n).exists() else MODD / n
        ld = s.load([f], resolve=resolve, sample_sheet=f"_sheet_{strain}.csv", organism="other")
        fi = s.filter(group_field="group")
        s.normalize()                                   # module default: TMM
        groups = sorted(sh.group.unique())
        contrasts = [f"{b}_{t} - {a}_{t}" for b, a, t in CONTRASTS]
        r = s.de("group", contrasts=contrasts, levels=groups)   # method: the module's default (auto)
        info[strain] = {"format": ld["format"], "genes": ld["genes"], "kept": fi.get("kept"),
                        "method": s.ops[-1].get("method"), "findings": [x["code"] for x in ld["findings"]],
                        "not_in_counts": ld.get("sample_sheet", {}).get("not_in_counts")}
        for b, a, t in CONTRASTS:
            key = next((k for k, v in s.de_runs.items() if v.get("b") == f"{b}_{t}" and v.get("a") == f"{a}_{t}"), None)
            if key is None or not s.de_runs[key].get("tested"):
                notes.append(f"{strain} {cname(b, a, t)} not tested")
                continue
            tb = s.de_runs[key]["table"]
            out.append(pd.DataFrame({"strain": strain, "contrast": cname(b, a, t), "gene": tb["feature"],
                                     "log2fc": tb["log2fc"], "pvalue": tb["p"], "fdr": tb["fdr"]}))
    de = pd.concat(out)
    de.to_csv(MODD / "de_results.csv", index=False)
    sig = de[(de.fdr <= FDR) & (de.log2fc.abs() > LFC)]
    summ = de.groupby(["strain", "contrast"]).agg(genes_tested=("pvalue", lambda x: int(x.notna().sum()))).reset_index()
    summ["up"] = [int(((sig.strain == s_) & (sig.contrast == c_) & (sig.log2fc > 0)).sum()) for s_, c_ in
                  zip(summ.strain, summ.contrast)]
    summ["down"] = [int(((sig.strain == s_) & (sig.contrast == c_) & (sig.log2fc < 0)).sum()) for s_, c_ in
                    zip(summ.strain, summ.contrast)]
    summ.to_csv(MODD / "summary.csv", index=False)
    (MODD / "module_info.json").write_text(json.dumps({"sessions": info, "notes": notes}, indent=1, default=str))
    return score(MODD, "module")


# ------------------------------------------------------------------------------------------------------- score
def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def _col(d, *names):
    low = {c.strip().lower(): c for c in d.columns}
    return next((low[n] for n in names if n in low), None)


def author_tables():
    warnings.filterwarnings("ignore")
    out = {}
    for strain, tag in (("FNN23", "FNN"), ("FNV", "FNV")):
        for b, a, t in CONTRASTS:
            suf = "30" if t == "30m" else "16h"
            p = RAW / "author_de" / f"{b}_{t}_vs_{a}_{t}_DE_result_{tag}_{suf}.xlsx"
            d = pd.read_excel(p)
            d = d.rename(columns={d.columns[0]: "gene"}).set_index("gene")
            out[(strain, cname(b, a, t))] = d
    return out


def _signed_calls(lfc, fdr):
    up = set(lfc.index[(fdr <= FDR) & (lfc > LFC)])
    dn = set(lfc.index[(fdr <= FDR) & (lfc < -LFC)])
    return up, dn


def score(run, label):
    run = Path(run)
    A = author_tables()
    q, notes, f1s = [], [], []
    d = _read(run, "de_results.csv")
    cols = None
    if d is not None:
        cols = [_col(d, "strain"), _col(d, "contrast"), _col(d, "gene", "feature", "geneid", "gene_id"),
                _col(d, "log2fc", "logfc", "log2foldchange"), _col(d, "fdr", "padj", "adj_p", "qvalue")]
    if d is None or None in cols:
        notes.append("de_results.csv missing or without strain,contrast,gene,log2fc,fdr: accuracy 0")
        acc = 0.0
    else:
        d = d.rename(columns=dict(zip(cols, ["strain", "contrast", "gene", "log2fc", "fdr"])))
        d["strain"] = d["strain"].astype(str).str.upper().str.replace("FNN$", "FNN23", regex=True)
        d["contrast"] = d["contrast"].astype(str).str.strip()
        for (strain, con), ref in A.items():
            g = d[(d.strain == strain) & (d.contrast.str.lower() == con.lower())]
            g = g.dropna(subset=["log2fc"]).drop_duplicates("gene").set_index("gene")
            ru, rd = _signed_calls(ref["logFC"], ref["FDR"])
            if not len(g):
                f1s.append(0.0)
                q.append({"quantity": f"{strain} {con}: up/down at |lfc|>1.5, FDR<=0.01", "reference": [len(ru), len(rd)],
                          "got": None, "diff": None, "ok": False, "source": "authors' edgeR table (repo)"})
                continue
            gu, gd = _signed_calls(g["log2fc"], pd.to_numeric(g["fdr"], errors="coerce"))
            tp = len(gu & ru) + len(gd & rd)
            n_ref, n_got = len(ru) + len(rd), len(gu) + len(gd)
            f1 = 1.0 if n_ref == 0 and n_got == 0 else (2 * tp / (n_ref + n_got))
            f1s.append(f1)
            both = g.index.intersection(ref.index)
            r = float(np.corrcoef(g.loc[both, "log2fc"].astype(float), ref.loc[both, "logFC"])[0, 1]) if len(both) > 2 else None
            mad = float(np.median(np.abs(g.loc[both, "log2fc"].astype(float) - ref.loc[both, "logFC"]))) if len(both) else None
            q.append({"quantity": f"{strain} {con}: up/down at |lfc|>1.5, FDR<=0.01", "reference": [len(ru), len(rd)],
                      "got": [len(gu), len(gd)], "diff": n_got - n_ref,
                      "rel_err": None if n_ref == 0 else round(abs(n_got - n_ref) / n_ref, 4),
                      "f1_signed_calls": round(f1, 4), "lfc_pearson_r": None if r is None else round(r, 4),
                      "lfc_median_abs_diff": None if mad is None else round(mad, 4),
                      "genes_tested": [int(ref["PValue"].notna().sum()), int(g["log2fc"].notna().sum())],
                      "ok": f1 >= 0.8, "source": f"authors' edgeR QL table analysis/DE_raw_data (repo {REPO})"})
        acc = float(np.mean(f1s)) if f1s else 0.0
        for e in PAPER_TEXT:
            g = d[(d.strain == e["strain"]) & (d.contrast.str.lower() == e["contrast"].lower())]
            g = g.dropna(subset=["log2fc"])
            gu, gd = _signed_calls(g.set_index("gene")["log2fc"], pd.to_numeric(g.set_index("gene")["fdr"], errors="coerce"))
            got = {"total": len(gu) + len(gd), "up": len(gu), "down": len(gd)}[e["what"]] if len(g) else None
            q.append({"quantity": f"paper text: {e['strain']} {e['contrast']} {e['what']}", "reference": e["value"],
                      "got": got, "diff": None if got is None else got - e["value"],
                      "rel_err": None if got is None or e["value"] == 0 else round(abs(got - e["value"]) / e["value"], 4),
                      "ok": got is not None and (abs(got - e["value"]) <= max(2, 0.2 * e["value"])),
                      "source": e["source"]})
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025, "assay": "bulk RNA-seq",
           "accuracy": round(max(0.0, min(1.0, acc)), 4),
           "accuracy_formula": "mean over 12 contrasts of the F1 of signed DE calls (|log2FC|>1.5, FDR<=0.01) vs the "
                               "authors' edgeR tables (empty vs empty = 1)",
           "quantities": q, "notes": notes, "run_dir": str(run)}
    if (Path(run) / "module_info.json").exists():
        res["module_info"] = json.loads((Path(run) / "module_info.json").read_text())
    out = HERE / "results" / f"{TASK}_{label}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        module()
    else:
        if not a.run:
            raise SystemExit("score RUN_DIR")
        score(a.run, a.label)


if __name__ == "__main__":
    main()
