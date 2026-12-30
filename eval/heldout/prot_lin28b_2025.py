"""HELD-OUT proteomics task: LIN28B knockdown in Daoy medulloblastoma cells, label-free DIA (Proteomes 2025).

Paper:  Role of LIN28B in the Regulation of Ribosomal Biogenesis and Lipid Metabolism in Medulloblastoma Brain Cancer
        Cells. Proteomes 2025;13(2):14 (PMC12015845, CC BY). DOI 10.3390/proteomes13020014.
Data:   Supplementary zip proteomes-13-00014-s001.zip on the PMC open-access bucket
        (pmc-oa-opendata.s3.amazonaws.com/PMC12015845.1/), file "Table S1-All data-ttest_2.xlsx": sheet ALL has 4865
        protein groups x 18 DIA runs (9 siNT control + 9 siLIN28B: three cultures each run in triplicate), log2 of the
        Spectronaut 14 LFQ quantities (cross-run normalised, single-hit proteins excluded), plus the authors' Perseus
        two-sample t-test (Difference, p, permutation q). Sheets UP (167) and DOWN (128) are the authors' hits.
        The task folder gets a Spectronaut-style wide protein report (linear PG.Quantity = 2^value; the 23 empty and
        6 zero cells become "Filtered") and a run sheet; the Perseus columns and hit sheets stay with the scorer.
Paper numbers (Results 3.2): "> 4800 proteins"; "295 proteins met the criteria for statistical significance with an FDR
  < 0.05 and a fold change > 1.5, of which 167 were significantly increased in abundance in the LIN28B knockdown cells,
  while 128 proteins were significantly decreased" (Table S1 sheets UP and DOWN hold exactly these 167 and 128).

Compared (hit = FDR < 0.05 and |fold change| >= 1.5, counted from the submitted proteins_de.csv):
  1. number of proteins up in siLIN28B: within 25% of 167;
  2. number down: within 25% of 128 (25% allows a moderated or per-culture test instead of Perseus' 9-vs-9 t-test
     with permutation FDR; a different count by more than that is a different analysis);
  3. recall of the authors' 167 up proteins among the submitted up hits >= 0.6;
  4. recall of the authors' 128 down proteins among the submitted down hits >= 0.6;
  5. Pearson correlation of the submitted log2 fold change with the authors' Perseus Difference, over the proteins in
     both tables (>= 1000 shared required), >= 0.95 (fold changes of the same normalised data should agree closely).
  Proteins match on the protein-group accession (PG.ProteinGroups), else on the gene name.
Accuracy = fraction of the 5 quantities ok. A missing proteins_de.csv scores 0.

Module run: ProtSession.load on the report with the run sheet, filter(group_field="condition") (module default,
>= 2 valid values in a group), process() ('auto': Spectronaut cross-run normalisation kept, log2), impute("none"),
de("condition", "siLIN28B - siNT") (module default moderated linear model over the 18 runs, as the authors used
the 18 runs).

    PYTHONPATH=. .venv/bin/python eval/heldout/prot_lin28b_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import math
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, fetch_pmc, num, read_out, save  # noqa: E402

TASK = "prot_lin28b_2025"
PMCID = "PMC12015845.1"
ZIP = "proteomes-13-00014-s001.zip"
XLSX = "Table S1-All data-ttest_2.xlsx"
PAPER = ("Role of LIN28B in the Regulation of Ribosomal Biogenesis and Lipid Metabolism in Medulloblastoma Brain "
         "Cancer Cells. Proteomes 2025;13(2):14")
DOI = "10.3390/proteomes13020014"
RAW, TASKD, MODD = dirs(TASK)
REPORT = "protein_report.tsv"
FC = math.log2(1.5)
REF_UP, REF_DOWN = 167, 128
SRC_TXT = "Proteomes 2025;13:14, Results 3.2; Table S1 sheets UP/DOWN"
SRC_TAB = "Table S1 sheet ALL, Perseus 'Difference' column"


def fetch():
    fetch_pmc(PMCID, [ZIP, f"{PMCID}.txt"], RAW)
    with zipfile.ZipFile(RAW / ZIP) as z:
        name = next(n for n in z.namelist() if n.endswith(XLSX))
        (RAW / XLSX).write_bytes(z.read(name))
    print("fetched", RAW)


def _sheet(name):
    return pd.read_excel(RAW / XLSX, sheet_name=name)


def build():
    d = _sheet("ALL")
    X = d.iloc[:, :18].astype(float)
    runs = [f"AM{i}" for i in range(1, 19)]
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    out = pd.DataFrame({"PG.ProteinGroups": d["PG.ProteinGroups"].astype(str), "PG.Genes": d["PG.Genes"],
                        "PG.ProteinDescriptions": d["PG.ProteinDescriptions"]})
    for i, r in enumerate(runs):
        v = X.iloc[:, i]
        out[f"[{i + 1}] {r}.PG.Quantity"] = [("Filtered" if not (x == x) or x <= 0 else f"{2 ** x:.6g}") for x in v]
    out.to_csv(TASKD / REPORT, sep="\t", index=False)
    pd.DataFrame({"run": runs, "condition": ["siNT"] * 9 + ["siLIN28B"] * 9}).to_csv(TASKD / "samples.csv",
                                                                                     index=False)
    (TASKD / "task.md").write_text(f"""# LIN28B knockdown in medulloblastoma cells: label-free proteomics

Daoy medulloblastoma cells were transfected with a non-targeting siRNA (siNT) or an siRNA against LIN28B (siLIN28B)
for 96 h. Three independent cultures per condition were each analysed three times by data-independent acquisition
(DIA) mass spectrometry, 18 runs in total (AM1-AM9 siNT, AM10-AM18 siLIN28B; the lab did not record which runs come
from the same culture). Proteins were quantified in Spectronaut (label-free, default cross-run normalisation,
single-hit proteins excluded).

Files:
- `{REPORT}`: Spectronaut protein report (wide), one row per protein group, `[n] AMn.PG.Quantity` per run;
  `Filtered` = not quantified;
- `samples.csv`: run and condition.

Question: which proteins change in abundance when LIN28B is knocked down? The lab calls a protein a hit when its
FDR is below 0.05 and its fold change is at least 1.5 (either direction).

Write:
- `proteins_de.csv` with columns `protein,gene,log2fc,pvalue,fdr` (one row per protein group tested; `protein` = the
  PG.ProteinGroups accession; log2fc = siLIN28B over siNT);
- `de_summary.csv` with columns `n_tested,n_up,n_down` (hits as defined above).
State the test, the normalisation and how you handled missing values and the repeated runs.
""")
    print("built", TASKD, sorted(p.name for p in TASKD.iterdir()))


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import proteomics
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)

    def resolve(n):
        return TASKD / n
    s = proteomics.ProtSession(ArtifactStore(MODD / "_store"))
    ld = s.load(REPORT, resolve=resolve, sample_sheet="samples.csv")
    f = s.filter(group_field="condition")
    p = s.process()
    s.impute("none")
    res = s.de("condition", contrasts="siLIN28B - siNT", levels=["siNT", "siLIN28B"])
    key = next(iter(k for k, v in s.de_runs.items() if v.get("tested")))
    t = s.de_runs[key]["table"]
    gmap = dict(zip(s.annot.protein_ids.astype(str), s.annot.gene.astype(str)))
    out = pd.DataFrame({"protein": t["feature"].astype(str).to_numpy(),
                        "gene": [gmap.get(str(x), "") for x in t["feature"]],
                        "log2fc": t["log2fc"].to_numpy(), "pvalue": t["p"].to_numpy(), "fdr": t["fdr"].to_numpy()})
    out.to_csv(MODD / "proteins_de.csv", index=False)
    hit = (out.fdr < 0.05) & (out.log2fc.abs() >= FC)
    pd.DataFrame({"n_tested": [int(out.pvalue.notna().sum())], "n_up": [int((hit & (out.log2fc > 0)).sum())],
                  "n_down": [int((hit & (out.log2fc < 0)).sum())]}).to_csv(MODD / "de_summary.csv", index=False)
    (MODD / "module_info.json").write_text(json.dumps(
        {"format": ld.get("format"), "quantity": ld.get("quantity"), "kept": f.get("kept"), "filter_rule": f.get("rule"),
         "normalization": p.get("normalization"), "steps": p.get("steps"),
         "de": res["contrasts"][0] if res.get("contrasts") else res}, indent=1, default=str))
    return score(MODD, "module")


def score(run, label="run"):
    run = Path(run)
    allp = _sheet("ALL")
    up_ref = set(_sheet("UP")["PG.ProteinGroups"].astype(str))
    down_ref = set(_sheet("DOWN")["PG.ProteinGroups"].astype(str))
    g2p = {}
    for pg, g in zip(allp["PG.ProteinGroups"].astype(str), allp["PG.Genes"].astype(str)):
        g2p.setdefault(str(g).upper(), pg)
    ids = set(allp["PG.ProteinGroups"].astype(str))
    diff = dict(zip(allp["PG.ProteinGroups"].astype(str), allp["Difference"].astype(float)))
    D = read_out(run, "proteins_de.csv")
    q = []
    if D is None:
        got = pd.DataFrame(columns=["pg", "log2fc", "fdr"])
    else:
        c = cols(D)
        pc, gc = c.get("protein"), c.get("gene")
        lc = c.get("log2fc") or c.get("logfc") or c.get("log2_fold_change")
        fc_ = c.get("fdr") or c.get("q") or c.get("qvalue") or c.get("padj") or c.get("adj_p")

        def key(r):
            p = str(r[pc]).strip() if pc else ""
            if p in ids:
                return p
            g = str(r[gc]).strip().upper() if gc else ""
            return g2p.get(g)
        got = pd.DataFrame({"pg": [key(r) for _, r in D.iterrows()],
                            "log2fc": [num(r[lc]) if lc else None for _, r in D.iterrows()],
                            "fdr": [num(r[fc_]) if fc_ else None for _, r in D.iterrows()]})
        got = got.dropna(subset=["pg"]).drop_duplicates("pg")
    lf = pd.to_numeric(got.log2fc, errors="coerce")
    fd = pd.to_numeric(got.fdr, errors="coerce")
    hit = (fd < 0.05) & (lf.abs() >= FC - 1e-9)
    up, down = set(got.pg[hit & (lf > 0)]), set(got.pg[hit & (lf < 0)])
    for name, n, ref in (("proteins up in siLIN28B (FDR<0.05, >=1.5-fold)", len(up), REF_UP),
                         ("proteins down in siLIN28B (FDR<0.05, >=1.5-fold)", len(down), REF_DOWN)):
        q.append({"quantity": name, "reference": ref, "got": n if D is not None else None,
                  "ok": D is not None and abs(n - ref) <= 0.25 * ref, "source": SRC_TXT})
    for name, s_got, s_ref in (("recall of the authors' up proteins", up, up_ref),
                               ("recall of the authors' down proteins", down, down_ref)):
        r = len(s_got & s_ref) / len(s_ref)
        q.append({"quantity": name, "reference": ">= 0.6", "got": round(r, 4) if D is not None else None,
                  "ok": D is not None and r >= 0.6, "source": "Table S1 sheets UP/DOWN"})
    m = got.assign(lf=lf).dropna(subset=["lf"])
    m = m[m.pg.isin(diff)]
    rr = float(np.corrcoef(m.lf, [diff[p] for p in m.pg])[0, 1]) if len(m) >= 1000 else None
    q.append({"quantity": "Pearson r, log2 fold change vs authors' Perseus Difference", "reference": ">= 0.95",
              "got": None if rr is None else {"r": round(rr, 4), "n": int(len(m))},
              "ok": rr is not None and rr >= 0.95, "source": SRC_TAB})
    acc = sum(x["ok"] for x in q) / len(q)
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025,
                              "assay": "proteomics (label-free DIA, Spectronaut)", "label": label,
                              "accuracy": round(acc, 4), "quantities": q,
                              "notes": "Authors: Perseus two-sample t-test over 9 vs 9 runs (technical repeats "
                                       "treated as replicates), permutation FDR."})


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
