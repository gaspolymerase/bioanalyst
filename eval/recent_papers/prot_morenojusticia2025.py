"""Proteomics on a recent paper: bulk muscle proteome of TNNT1 nemaline myopathy vs controls (no model, no agent).

Paper: Moreno-Justicia R, Van der Stede T, Stocks B, Laitila J, Seaborne RA, Van de Loock A, Lievens E, Samodova D,
Marin-Arraiza L, Dmytriyeva O, Browaeys R, Van Vossel K, Moesgaard L, Yigit N, Anckaert J, Weyns A, Van Thienen R,
Sahl RE, Zanoteli E, Lawlor MW, Wierer M, Mestdagh P, Vandesompele J, Ochala J, Hostrup M, Derave W, Deshmukh AS.
"Human skeletal muscle fiber heterogeneity beyond myosin heavy chains." Nat Commun 2025;16:1764.
doi 10.1038/s41467-025-56896-6. Bulk validation (revision, 2024) of the nemaline-myopathy single-fiber result: muscle
lysates of 3 TNNT1-nemaline myopathy patients and 3 controls, timsTOF (diaPASEF, 30 samples/day), DIA-NN protein
groups matrix.

Data: the paper's code repository, https://github.com/rmj822/human_skeletal_muscle_fiber_heterogeneity_beyond_myosin_heavy_chains
(data-raw/nemaline_myopathy_bulk.pg_matrix.tsv, 2,027 protein groups x 6 runs; fetched via raw.githubusercontent.com;
no licence file in the repository: public code accompanying an open-access CC BY paper). The authors' analysis is
R/figure_6/figure_6_S4.R in the same repository: log2, PhosR::selectGrps(percent = 0.7), limma
normalizeBetweenArrays(method = "quantile"), lmFit ~0 + group, contrast troponin - control, eBayes, BH; volcano
"TNNT1-NM vs control" (the paper's supplementary figure for Fig. 6, doc/figures/figure_6_S4/figure_6_S4C.png).

Compared: the 12 proteins the authors label on that volcano. Reference log2 FC (TNNT1-NM - control) read off the
figure's point positions (axis-calibrated pixels; reading error about +-0.2 log2) and their class: all 12 are drawn as
filled points of the "FDR < 0.05" classes (up: RCC1, ASPN, BGN, COL6A2, SOD3, ANXA5, ANXA1; down: TNNT1, CKMT2,
COX5A, ATP5PF, NDUFA5). A protein is ok when the run's log2 FC has the same sign, lies within max(0.75, 25%) of the
figure value, and its FDR < 0.05. Reported beside it (no reference number in the paper's text): groups tested and
hits at FDR < 0.05.

Accuracy = fraction of the 12 labelled proteins that are ok. A missing proteins_de.csv = accuracy 0.

    PYTHONPATH=. .venv/bin/python eval/recent_papers/prot_morenojusticia2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "prot_morenojusticia2025"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RP = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = RP / "raw" / TASK, RP / "tasks" / TASK, RP / "module" / TASK
REPO = "rmj822/human_skeletal_muscle_fiber_heterogeneity_beyond_myosin_heavy_chains"
BASE = f"https://raw.githubusercontent.com/{REPO}/HEAD/"
FILES = {"data-raw/nemaline_myopathy_bulk.pg_matrix.tsv": "nemaline_myopathy_bulk.pg_matrix.tsv",
         "R/figure_6/figure_6_S4.R": "figure_6_S4.R",
         "doc/figures/figure_6_S4/figure_6_S4C.png": "figure_6_S4C.png"}
PG = "nemaline_myopathy_bulk.pg_matrix.tsv"
PAPER = ("Moreno-Justicia R et al. Human skeletal muscle fiber heterogeneity beyond myosin heavy chains. "
         "Nat Commun 2025;16:1764")
DOI = "10.1038/s41467-025-56896-6"
FIG = "volcano 'TNNT1-NM vs control' (supplementary figure to Fig. 6; repo doc/figures/figure_6_S4/figure_6_S4C.png)"
# gene: log2FC read off the figure (x pixel -> data, 32.7 px per log2 unit, 0 at x = 312 px)
REFERENCE = {"RCC1": 10.6, "ASPN": 4.0, "BGN": 4.2, "COL6A2": 3.0, "SOD3": 2.4, "ANXA5": 1.5, "ANXA1": 1.4,
             "TNNT1": -5.8, "CKMT2": -2.75, "NDUFA5": -2.4, "COX5A": -2.2, "ATP5PF": -1.75}


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    for src, dst in FILES.items():
        p = RAW / dst
        if p.exists() and p.stat().st_size > 0:
            continue
        req = urllib.request.Request(BASE + src, headers={"User-Agent": "bioanalyst-eval"})
        with urllib.request.urlopen(req, timeout=300) as r, open(p, "wb") as f:
            shutil.copyfileobj(r, f)
    print(json.dumps({"fetched": {p.name: p.stat().st_size for p in RAW.iterdir()}}))


def build():
    TASKD.mkdir(parents=True, exist_ok=True)
    shutil.copy2(RAW / PG, TASKD / PG)
    head = (RAW / PG).read_text().split("\n", 1)[0].split("\t")
    runs = [Path(c.replace("\\", "/")).name for c in head[5:]]
    rows = []
    for r in runs:
        m = re.search(r"_(control|troponin)_(\d)_", r)
        rows.append({"run": r, "condition": "control" if m.group(1) == "control" else "TNNT1_NM",
                     "subject": f"{'C' if m.group(1) == 'control' else 'T'}{m.group(2)}"})
    pd.DataFrame(rows).to_csv(TASKD / "samples.csv", index=False)
    (TASKD / "task.md").write_text(SHEET)
    print(json.dumps({"task": str(TASKD), "runs": rows}))


SHEET = """# Proteomics analysis task (nemaline myopathy muscle vs control muscle, DIA)

`nemaline_myopathy_bulk.pg_matrix.tsv` is the DIA-NN protein-groups matrix (`report.pg_matrix.tsv`; MaxLFQ
quantities, DIA-NN's default cross-run normalisation) of six skeletal-muscle lysates measured by diaPASEF on a
timsTOF (Evosep One, 30 samples per day). `samples.csv` maps each run (the file name at the end of the column header)
to its condition and subject:
- `control`: muscle from three individuals without muscle disease (C1-C3);
- `TNNT1_NM`: muscle from three patients with nemaline myopathy caused by mutations in TNNT1 (T1-T3).
One lysate per individual (biological replicates).

Find the proteins that differ in abundance between TNNT1_NM and control muscle, say how much is missing, and which
biological processes change.

Write `proteins_de.csv` with columns `protein,gene,log2fc,pvalue,fdr` (one row per protein group tested; protein =
the `Protein.Group` as in the table; gene = its `Genes` entry; log2fc = log2(TNNT1_NM / control); fdr =
Benjamini-Hochberg) and `summary.csv` with columns `quantity,value` (rows `groups_in_table`, `groups_tested`,
`up_fdr005`, `down_fdr005`, `missing_pct`), and explain any problems with the data.
"""


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import proteomics
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    r0 = proteomics.read_protein_table(TASKD / PG)
    samples = list(r0["intensities"].columns)
    sheet = pd.read_csv(TASKD / "samples.csv")
    cond = {}
    for s in samples:
        hit = sheet[[str(r).startswith(str(s)) or str(s) in str(r) for r in sheet.run]]
        cond[s] = hit.condition.iloc[0] if len(hit) else None
    pd.DataFrame({"sample": samples, "condition": [cond[s] for s in samples]}).to_csv(MODD / "_sheet.csv", index=False)

    def resolve(n):
        return TASKD / n if (TASKD / n).exists() else MODD / n
    s = proteomics.ProtSession(ArtifactStore(MODD / "_store"))
    ld = s.load(PG, resolve=resolve, sample_sheet="_sheet.csv")
    f = s.filter(group_field="condition")          # module defaults: >= 2 valid values in at least one group
    p = s.process()                                 # 'auto': DIA-NN MaxLFQ left as it is
    m = s.missingness(group_field="condition")
    s.impute("none")
    res = s.de("condition", contrasts="TNNT1_NM - control", levels=["control", "TNNT1_NM"])
    key = next(iter(k for k, v in s.de_runs.items() if v.get("tested")))
    t = s.de_runs[key]["table"]
    ann = s.annot
    genes = ann.loc[ann.protein_ids.isin(t["feature"])].set_index("protein_ids")
    gcol = next((c for c in ("genes", "gene", "label") if c in ann.columns), None)
    out = pd.DataFrame({"protein": t["feature"].to_numpy(),
                        "gene": [genes.at[x, gcol] if gcol and x in genes.index else "" for x in t["feature"]],
                        "log2fc": t["log2fc"].to_numpy(), "pvalue": t["p"].to_numpy(), "fdr": t["fdr"].to_numpy()})
    out.to_csv(MODD / "proteins_de.csv", index=False)
    sig = out[out.fdr < 0.05]
    pd.DataFrame({"quantity": ["groups_in_table", "groups_tested", "up_fdr005", "down_fdr005", "missing_pct"],
                  "value": [ld["protein_groups"], int(out.pvalue.notna().sum()), int((sig.log2fc > 0).sum()),
                            int((sig.log2fc < 0).sum()), m.get("missing_pct")]}).to_csv(MODD / "summary.csv", index=False)
    (MODD / "module_info.json").write_text(json.dumps(
        {"quantity": ld.get("quantity"), "format": ld.get("format"), "kept": f["kept"], "filter_rule": f["rule"],
         "normalization": p["normalization"], "steps": p["steps"], "missing_pct": m.get("missing_pct"),
         "load_findings": [x["code"] for x in ld["findings"]], "de": res["contrasts"][0] if res.get("contrasts") else res},
        indent=1, default=str))
    return score(MODD, "module")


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


def _gene_map():
    pg = pd.read_csv(RAW / PG, sep="\t", usecols=["Protein.Group", "Genes"])
    return dict(zip(pg["Protein.Group"].astype(str), pg["Genes"].astype(str)))


def score(run, label):
    run = Path(run)
    q, notes, ok_n = [], [], 0
    d = _read(run, "proteins_de.csv")
    lc = _col(d, "log2fc", "logfc", "log2_fc") if d is not None else None
    fc = _col(d, "fdr", "adj_p", "padj", "adj.p.val", "qvalue") if d is not None else None
    if d is None or lc is None or fc is None:
        notes.append("proteins_de.csv missing or without log2fc/fdr: accuracy 0")
        acc = 0.0
    else:
        gm = _gene_map()
        gc, pc = _col(d, "gene", "genes"), _col(d, "protein", "protein.group", "protein_group", "protein_ids")
        genes = d[gc].astype(str) if gc else d[pc].astype(str).map(lambda x: gm.get(x, x))
        if pc and gc is None:
            notes.append("no gene column: genes from the protein IDs via the table")
        d = d.assign(_g=genes.str.split(";").str[0].str.upper(), _l=pd.to_numeric(d[lc], errors="coerce"),
                     _f=pd.to_numeric(d[fc], errors="coerce"))
        for g, ref in REFERENCE.items():
            hit = d[d._g == g].dropna(subset=["_l"])
            if not len(hit):
                q.append({"quantity": f"{g} log2FC (TNNT1-NM - control)", "reference": ref, "got": None,
                          "diff": None, "ok": False, "source": FIG, "note": "not tested / not in output"})
                continue
            r = hit.iloc[0]
            tol = max(0.75, 0.25 * abs(ref))
            ok = bool(np.sign(r._l) == np.sign(ref) and abs(r._l - ref) <= tol and r._f < 0.05)
            ok_n += ok
            q.append({"quantity": f"{g} log2FC (TNNT1-NM - control)", "reference": ref, "got": round(float(r._l), 3),
                      "diff": round(float(r._l - ref), 3), "fdr": float(f"{r._f:.3g}") if pd.notna(r._f) else None,
                      "ok": ok, "source": FIG + "; drawn in the FDR < 0.05 class"})
        acc = ok_n / len(REFERENCE)
        sig = d[d._f < 0.05]
        q.append({"quantity": "groups tested", "reference": None, "got": int(d._l.notna().sum()), "diff": None,
                  "ok": None, "source": "no number in the paper"})
        q.append({"quantity": "hits at FDR < 0.05 (up / down)", "reference": None,
                  "got": [int((sig._l > 0).sum()), int((sig._l < 0).sum())], "diff": None, "ok": None,
                  "source": "no number in the paper"})
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025, "assay": "proteomics (DIA, DIA-NN)",
           "accuracy": round(acc, 4),
           "accuracy_formula": "fraction of the 12 proteins labelled on the authors' volcano with the right sign, "
                               "log2FC within max(0.75, 25%) of the figure value and FDR < 0.05",
           "quantities": q, "notes": notes, "run_dir": str(run)}
    if (run / "module_info.json").exists():
        res["module_info"] = json.loads((run / "module_info.json").read_text())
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
