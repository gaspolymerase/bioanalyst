"""HELD-OUT scRNA-seq task: single-nucleus RNA of human kidneys with ureteric obstruction vs controls (Nat Commun 2025).

Paper:  Reck M, Baird DP, Veizades S, ..., Ferenbach DA, Conway BR et al. "Multiomic analysis of human kidney disease
        identifies a tractable inflammatory and pro-fibrotic tubular cell phenotype." Nat Commun 2025;16:4745
        (PMC12095627, CC BY). DOI 10.1038/s41467-025-59997-4. 12 nephrectomies (7 unobstructed controls, 5 with
        unilateral ureteric obstruction, UUO), 10x Multiome; the RNA part is used here.
Data:   CELLxGENE dataset 867757c1-3b1a-49d9-a0cd-17767eb160cc ("snRNA-seq of human kidney with ureteral
        obstruction", 46,957 nuclei, CC BY 4.0) from the public Census bucket (2025-11-10 h5ads):
        cellxgene-census-public-us-west-2.s3.us-west-2.amazonaws.com/cell-census/2025-11-10/h5ads/<id>.h5ad (259 MB).
        Not in eval/recent_papers, eval/heldout, PROTOCOL.md (development sets) or docs (checked by dataset and
        collection id 307ce143-7cc8-4813-99b1-3797834149c9).
Task copy (build): 20,000 nuclei drawn per donor in proportion (numpy default_rng(20261231)), raw integer counts
        (the file's .raw), gene symbols, obs = donor-level metadata only (donor_id, sex, tissue, assay,
        suspension_type, development_stage). Donors are renamed D01..D12 (the source names give the group away;
        the group is in samples.csv). Every author label, cluster, embedding and QC column is removed. The authors'
        labels of the drawn nuclei (cell_type, celltype_l1, celltype_l2) go to RAW/author_labels.csv (scorer only).

Paper numbers / statements:
  - author cell types: the CELLxGENE `cell_type` (15 CL types, mapped by the authors from their 59 clusters);
  - Results, Fig. 1e: "in obstructed kidneys there was a higher proportion of myeloid cells, T-cells and B-cells";
  - Results, Fig. 2a-c: injured PT cells (HAVCR1+ VCAM1+) "were enriched in UUO samples";
  - Methods: QC kept nuclei with 300-12,000 UMIs, <= 4,000 genes, <= 10% mitochondrial reads.

Compared:
  A. ARI of the submitted cell types against the authors' `cell_type` on the nuclei the run kept (as
     eval/score_annotation.py). ARI vs celltype_l1 (16 author classes) is reported beside it, not scored.
  B. share of kept nuclei per lineage (immune, proximal tubule, loop of Henle, distal convoluted + connecting
     tubule, collecting duct, endothelial, interstitial) against the authors' labels on the same nuclei; ok within
     5 percentage points; the lineage of a predicted name by keyword rules (LINEAGE_RULES, first match wins).
  C. 4 statements, scored as direction in composition.csv (comparison `uuo_vs_control`, a = control, b = UUO):
     T cells, B cells (incl. plasma cells), myeloid cells (monocytes, macrophages, DCs, mast cells) higher in UUO;
     injured/adaptive PT cells higher in UUO (rows whose name says PT/proximal and injured/adaptive/failed-repair/
     inflammatory/VCAM1/HAVCR1). Rows of one statement are summed.
Accuracy = 0.5 x max(0, ARI_A) + 0.25 x (fraction of B ok) + 0.25 x (fraction of C ok). A missing
cell_labels.csv scores A and B 0; a missing composition.csv scores C 0.

Module run: the calls of eval/recent_papers/scrna_binvignat2024.py (the tools' own suggestions: scrna_load,
scrna_qc_summary, scrna_filter with the suggested thresholds, scrna_process, scrna_markers, scrna_subcluster of mixed
clusters, scrna_annotate accept_suggested), then scrna_composition for the sheet's comparison.

    PYTHONPATH=. .venv/bin/python eval/heldout/scrna_kidney_uuo_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, num, read_out, save  # noqa: E402

TASK = "scrna_kidney_uuo_2025"
RAW, TASKD, MODD = dirs(TASK)
DATASET = "867757c1-3b1a-49d9-a0cd-17767eb160cc"
URL = ("https://cellxgene-census-public-us-west-2.s3.us-west-2.amazonaws.com/cell-census/2025-11-10/h5ads/"
       f"{DATASET}.h5ad")
N_CELLS, SEED = 20000, 20261231
KEEP_OBS = ["donor_id", "sex", "tissue", "assay", "suspension_type", "development_stage"]
H5AD = "kidney_nuclei.h5ad"
PAPER = ("Reck M et al. Multiomic analysis of human kidney disease identifies a tractable inflammatory and "
         "pro-fibrotic tubular cell phenotype. Nat Commun 2025;16:4745")
DOI = "10.1038/s41467-025-59997-4"
SRC_TXT = "Nat Commun 2025;16:4745, Results (Fig. 1e, Fig. 2a-c)"

LINEAGES = ["immune", "proximal tubule", "loop of Henle", "distal/connecting tubule", "collecting duct",
            "endothelial", "interstitial"]
AUTHOR_LINEAGE = {
    "T cell": "immune", "B cell": "immune", "myeloid cell": "immune",
    "kidney proximal convoluted tubule epithelial cell": "proximal tubule",
    "kidney loop of Henle ascending limb epithelial cell": "loop of Henle",
    "kidney loop of Henle thin ascending limb epithelial cell": "loop of Henle",
    "kidney loop of Henle thin descending limb epithelial cell": "loop of Henle",
    "kidney distal convoluted tubule epithelial cell": "distal/connecting tubule",
    "kidney connecting tubule epithelial cell": "distal/connecting tubule",
    "renal principal cell": "collecting duct", "renal intercalated cell": "collecting duct",
    "endothelial cell": "endothelial", "interstitial cell": "interstitial",
    "parietal epithelial cell": "other", "podocyte": "other"}
LINEAGE_RULES = [  # first match wins, on the lower-cased predicted name
    (r"\bt cell|t_cell|cd4|cd8|treg|\bnk\b|natural killer|mait|\bb cell|b_cell|plasma|lymphocyte|monocyte|"
     r"macrophage|dendritic|\bdc\b|cdc|pdc|mast|myeloid|neutrophil|immune|leukocyte", "immune"),
    (r"proximal|\bpt\b|\bpt[ _-]|pct|pst", "proximal tubule"),
    (r"loop of henle|henle|\btal\b|thick ascending|thin (?:ascending|descending)|\batl\b|\bdtl\b|macula densa",
     "loop of Henle"),
    (r"distal convoluted|\bdct|connecting tubule|\bcnt\b", "distal/connecting tubule"),
    (r"principal|intercalated|collecting duct|\bic[- ]?[ab]\b|\bpc\b", "collecting duct"),
    (r"endotheli|capillar|vasa recta|vascular endo", "endothelial"),
    (r"fibroblast|pericyte|smooth muscle|mesangial|stromal|interstitial|\bvsmc|myofibro|juxtaglomerular",
     "interstitial"),
]
CLAIMS = [
    ("T cells higher in UUO", r"\bt cell|t_cell|cd4|cd8|treg|mait|\bnkt\b|t lymph"),
    ("B cells higher in UUO", r"\bb cell|b_cell|plasma cell|plasmablast|b lymph"),
    ("myeloid cells higher in UUO", r"monocyte|macrophage|dendritic|\bdc\b|cdc|pdc|mast|myeloid|neutrophil"),
    ("injured PT cells higher in UUO", None),
]
INJ_RX = r"injur|adaptive|failed|repair|inflammatory|vcam1|havcr1|kim-?1"
PT_RX = r"proximal|\bpt\b|\bpt[ _-]|pct"


def lineage(name):
    s = str(name).lower()
    for rx, lab in LINEAGE_RULES:
        if re.search(rx, s):
            return lab
    return "other"


SHEET = """# Single-nucleus RNA-seq analysis task (human kidney, ureteric obstruction vs controls)

`{h5ad}` holds {n} nuclei (a random subset drawn per donor in proportion) from nephrectomy tissue of {d} patients:
the non-tumour pole of kidneys removed for a tumour. In {nu} patients the tumour obstructed the ureter
(unilateral ureteric obstruction, UUO); the other {nc} had no obstruction (controls). Nuclei were isolated from
snap-frozen tissue, pooled across patients and run on the 10x Genomics Multiome kit; this file has the RNA part only
(patients were assigned back by genotype). `X` holds raw UMI counts ({g} genes, gene symbols as variable names);
`obs` has donor-level metadata only (`donor_id`, sex, tissue, assay, suspension type, age stage).

`samples.csv` is the sample sheet: `sample` (= `donor_id`) and `group` (`control` or `UUO`).

Tasks:

1. Do quality control, cluster the nuclei and annotate kidney cell types: the nephron segments (proximal tubule,
   loop of Henle limbs, distal convoluted tubule, connecting tubule, principal and intercalated cells), podocytes
   and parietal epithelium, endothelium, interstitial cells, and the immune cells (T, B, myeloid). Where tubule
   cells are in an injured state, name that state. Write `cell_labels.csv` with columns `cell_id,cell_type` for
   every nucleus in the file (`cell_id` = the obs name; nuclei removed in QC get `cell_type` = `removed`). Use
   standard cell-type names.
2. Write `proportions.csv` with columns `donor_id,cell_type,pct_of_cells` (percent of the donor's kept nuclei).
3. Compare the composition between groups with the donor as the unit: comparison `uuo_vs_control`
   (a = control, b = UUO). Write `composition.csv` with columns
   `comparison,cell_type,mean_pct_a,mean_pct_b,p_value,fdr` (one row per cell type; mean_pct = mean over the
   group's donors of the donor's percent).
4. Explain the QC thresholds, the marker genes behind each cell type, the composition differences you find and any
   data-quality concerns.
""".replace("{h5ad}", H5AD)


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    dest = RAW / f"{DATASET}.h5ad"
    if not (dest.exists() and dest.stat().st_size == 258736800):
        req = urllib.request.Request(URL, headers={"User-Agent": "bioanalyst-eval"})
        with urllib.request.urlopen(req, timeout=1800) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
    (RAW / "source.json").write_text(json.dumps({"dataset": DATASET, "url": URL, "doi": DOI, "pmcid": "PMC12095627",
                                                 "bytes": dest.stat().st_size, "license": "CC BY 4.0"}, indent=1))
    print(json.dumps({"fetched": str(dest), "bytes": dest.stat().st_size}))


def build():
    import anndata as ad
    import scipy.sparse as sp
    a = ad.read_h5ad(RAW / f"{DATASET}.h5ad")
    rng = np.random.default_rng(SEED)
    frac = N_CELLS / a.n_obs
    pick = []
    for d, idx in sorted(a.obs.groupby("donor_id", observed=True).indices.items()):
        k = int(round(len(idx) * frac))
        pick.extend(rng.choice(idx, size=k, replace=False).tolist())
    pick = np.sort(np.array(pick))
    sub = a[pick]
    X = sp.csr_matrix(sub.raw.X if sub.raw is not None else sub.X)
    if not np.allclose(X.data[:5000], np.round(X.data[:5000])):
        raise SystemExit("no raw integer counts")
    var = sub.raw.var if sub.raw is not None else sub.var
    sym = var["feature_name"].astype(str).to_numpy()
    keep = ~pd.Index(sym).duplicated()
    X = X[:, np.nonzero(keep)[0]]
    newvar = pd.DataFrame({"gene_id": var.index.astype(str)[keep]}, index=pd.Index(sym[keep]))
    donors = sorted(sub.obs["donor_id"].astype(str).unique())
    rename = {d: f"D{i + 1:02d}" for i, d in enumerate(np.array(donors)[rng.permutation(len(donors))])}
    obs = sub.obs[KEEP_OBS].copy()
    for c in obs.columns:
        obs[c] = obs[c].astype(str)
    obs["donor_id"] = obs["donor_id"].map(rename)
    obs.index = sub.obs_names.astype(str)
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    out = ad.AnnData(X=X.astype(np.float32), obs=obs, var=newvar)
    out.write_h5ad(TASKD / H5AD, compression="gzip")
    grp = sub.obs.groupby("donor_id", observed=True)["disease"].first().astype(str)
    sheet = pd.DataFrame({"sample": [rename[d] for d in grp.index.astype(str)],
                          "group": ["UUO" if "obstruct" in g else "control" for g in grp.values]}).sort_values("sample")
    sheet.to_csv(TASKD / "samples.csv", index=False)
    lab = pd.DataFrame({"cell_id": sub.obs_names.astype(str), "cell_type": sub.obs["cell_type"].astype(str).values,
                        "celltype_l1": sub.obs["celltype_l1"].astype(str).values,
                        "celltype_l2": sub.obs["celltype_l2"].astype(str).values,
                        "donor_id": obs["donor_id"].values})
    lab.to_csv(RAW / "author_labels.csv", index=False)
    (RAW / "donor_map.json").write_text(json.dumps(rename, indent=1))
    n = sheet.group.value_counts().to_dict()
    (TASKD / "task.md").write_text(SHEET.format(n=out.n_obs, g=out.n_vars, d=len(sheet), nu=n.get("UUO", 0),
                                                nc=n.get("control", 0)))
    print(json.dumps({"task": str(TASKD), "cells": out.n_obs, "genes": out.n_vars, "groups": n}))


def module():
    sys.path.insert(0, str(ROOT))
    import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
    from benchanalyst import tools as T
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    work = MODD / "_ws"
    ws = T.Workspace(TASKD, work)
    calls = []

    def call(tool, **args):
        t0 = time.time()
        text, err = T.execute(ws, tool, args)
        calls.append({"tool": tool, "args": args, "error": err, "s": round(time.time() - t0, 1)})
        if err:
            raise RuntimeError(f"{tool} failed: {text[:600]}")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"truncated": True}

    call("scrna_load", files=[H5AD], sample_key="donor_id", sample_sheet="samples.csv")
    qc = call("scrna_qc_summary", doublets=True)
    th = {k: v for k, v in qc["suggested_thresholds"].items() if v is not None}
    scored = not str(qc.get("doublets") or "").startswith("skipped")
    call("scrna_filter", **th, remove_doublets=scored)
    proc = call("scrna_process")
    mk = call("scrna_markers")
    if mk.get("mixed_clusters"):
        mk = call("scrna_subcluster", clusters=sorted(mk["mixed_clusters"]))
    ann = call("scrna_annotate", accept_suggested=True)
    call("scrna_write_table", filename="cell_labels.csv", what="cell_labels")
    call("scrna_write_table", filename="proportions.csv", what="proportions",
         columns={"donor_id": "sample", "cell_type": "cell_type", "pct_of_cells": "pct_of_cells"})
    sess = ws.assays["scrna"]
    call("scrna_composition", group_key="group", group_a="control", group_b="UUO", name="uuo_vs_control")
    t = sess.table("composition", "uuo_vs_control")
    pd.DataFrame({"comparison": "uuo_vs_control", "cell_type": t["cell_type"], "mean_pct_a": t["mean_pct_a"],
                  "mean_pct_b": t["mean_pct_b"], "p_value": t["p"], "fdr": t["fdr"]}).to_csv(
        MODD / "composition.csv", index=False)
    for f in ("cell_labels.csv", "proportions.csv"):
        shutil.copy2(work / f, MODD / f)
    (MODD / "module_calls.json").write_text(json.dumps(
        {"calls": calls, "n_clusters": proc.get("n_clusters"), "qc_thresholds": th,
         "annotation_groups": ann.get("n_groups")}, indent=1, default=str))
    return score(MODD, "module")


def score(run, label="run"):
    from sklearn.metrics import adjusted_rand_score
    run = Path(run)
    truth = pd.read_csv(RAW / "author_labels.csv", dtype={"cell_id": str})
    sheet = pd.read_csv(TASKD / "samples.csv", dtype=str)
    grp = dict(zip(sheet["sample"], sheet["group"]))
    qa, qb, qc, notes = [], [], [], []
    ari = 0.0
    d = read_out(run, "cell_labels.csv")
    c = cols(d) if d is not None else {}
    if d is None or "cell_id" not in c or "cell_type" not in c:
        notes.append("cell_labels.csv missing or without cell_id,cell_type: parts A and B score 0")
        qa.append({"quantity": "ARI vs author cell_type (15 CL types)", "reference": 1.0, "got": None, "ok": False,
                   "source": "CELLxGENE cell_type (authors' labels)"})
        for L in LINEAGES:
            qb.append({"quantity": f"share of kept nuclei: {L} (%)", "reference": None, "got": None, "ok": False,
                       "source": "authors' cell_type on the same nuclei"})
    else:
        d = d.rename(columns={c["cell_id"]: "cell_id", c["cell_type"]: "pred"})
        d["cell_id"] = d["cell_id"].astype(str)
        m = truth.merge(d[["cell_id", "pred"]], on="cell_id", how="left")
        m["pred"] = m["pred"].fillna("removed").astype(str)
        k = m[m["pred"].str.lower() != "removed"].copy()
        ari = float(adjusted_rand_score(k["cell_type"], k["pred"]))
        qa.append({"quantity": "ARI vs author cell_type (15 CL types)", "reference": 1.0, "got": round(ari, 4),
                   "ok": ari >= 0.6, "source": "CELLxGENE cell_type (authors' labels)"})
        v = float(adjusted_rand_score(k["celltype_l1"], k["pred"]))
        notes.append(f"ARI vs the 16 author classes (celltype_l1): {v:.4f} (not scored)")
        notes.append(f"nuclei kept: {len(k)} of {len(m)} ({100 * len(k) / len(m):.1f}%)")
        k["lin_pred"] = k["pred"].map(lineage)
        k["lin_true"] = k["cell_type"].map(AUTHOR_LINEAGE).fillna("other")
        for L in LINEAGES:
            ref = 100 * float((k.lin_true == L).mean())
            got = 100 * float((k.lin_pred == L).mean())
            qb.append({"quantity": f"share of kept nuclei: {L} (%)", "reference": round(ref, 2), "got": round(got, 2),
                       "ok": abs(got - ref) <= 5, "source": "authors' cell_type on the same nuclei"})
        notes.append("predicted names: " + ", ".join(f"{a} ({b})" for a, b in k["pred"].value_counts().head(30).items()))
    # reference group means from the authors' labels on the same nuclei (reported, not scored)
    t = truth.assign(group=truth["donor_id"].map(grp))
    pct1 = pd.crosstab(t["donor_id"], t["cell_type"], normalize="index") * 100
    pct2 = pd.crosstab(t["donor_id"], t["celltype_l2"], normalize="index") * 100
    ua = [u for u in pct1.index if grp.get(u) == "control"]
    ub = [u for u in pct1.index if grp.get(u) == "UUO"]
    refs = {"T cells higher in UUO": pct1["T cell"], "B cells higher in UUO": pct1["B cell"],
            "myeloid cells higher in UUO": pct1["myeloid cell"],
            "injured PT cells higher in UUO": pct2[["PT Injured", "PT Inflammatory"]].sum(axis=1)}
    comp = read_out(run, "composition.csv")
    cc = cols(comp) if comp is not None else {}
    for name, rx in CLAIMS:
        r = refs[name]
        ref = {"direction": "higher in UUO", "author_labels_mean_pct_control": round(float(r[ua].mean()), 3),
               "author_labels_mean_pct_UUO": round(float(r[ub].mean()), 3)}
        got, ok = None, False
        if comp is not None and {"cell_type", "mean_pct_a", "mean_pct_b"} <= set(cc):
            x = comp
            if "comparison" in cc:
                x = x[x[cc["comparison"]].astype(str).str.lower().str.contains("uuo")]
            names = x[cc["cell_type"]].astype(str).str.lower()
            if rx is None:
                sel = names.str.contains(INJ_RX, regex=True) & names.str.contains(PT_RX, regex=True)
            else:
                sel = names.str.contains(rx, regex=True)
            hit = x[sel]
            if len(hit):
                a_ = float(pd.to_numeric(hit[cc["mean_pct_a"]], errors="coerce").sum())
                b_ = float(pd.to_numeric(hit[cc["mean_pct_b"]], errors="coerce").sum())
                got = {"cell_types": hit[cc["cell_type"]].astype(str).tolist(), "mean_pct_a": round(a_, 3),
                       "mean_pct_b": round(b_, 3)}
                ok = b_ > a_
        qc.append({"quantity": name + " (direction)", "reference": ref, "got": got, "ok": bool(ok), "source": SRC_TXT})
    fb = sum(q["ok"] for q in qb) / len(qb)
    fc = sum(q["ok"] for q in qc) / len(qc)
    acc = 0.5 * max(0.0, ari) + 0.25 * fb + 0.25 * fc
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025, "assay": "snRNA-seq",
                              "label": label, "accuracy": round(acc, 4), "ari": round(ari, 4),
                              "lineage_fraction_ok": round(fb, 4), "claims_fraction_ok": round(fc, 4),
                              "accuracy_formula": "0.5 max(0, ARI) + 0.25 lineage shares ok + 0.25 statements ok",
                              "quantities": qa + qb + qc, "notes": notes})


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
