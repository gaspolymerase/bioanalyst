"""scRNA-seq on a recent paper: PBMCs of rheumatoid arthritis patients and matched controls (no model, no agent).

Paper: Binvignat M, Miao BY, Wibrand C, Yang MM, Rychkov D, Flynn E, Nititham J, Tamaki W, Khan U, Carvidi A,
Krueger M, Niemi E, Sun Y, Fragiadakis GK, Sellam J, Mariotti-Ferrandiz E, Klatzmann D, Gross AJ, Ye CJ, Butte AJ,
Criswell LA, Nakamura MC, Sirota M. "Single-cell RNA-Seq analysis reveals cell subsets and gene signatures associated
with rheumatoid arthritis disease activity." JCI Insight 2024;9(16):e178499. doi 10.1172/jci.insight.178499
(CC BY 4.0). 18 RA patients and 18 matched controls, PBMCs, 10x 3' v3; 18 author subsets.

Data: CELLxGENE dataset d18736c3-6292-4379-919a-d6d973204c87 (collection e1a9ca56-f2ee-435d-980a-4f49ab7a952b,
108,717 cells, CC BY 4.0), from the public Census bucket:
https://cellxgene-census-public-us-west-2.s3.us-west-2.amazonaws.com/cell-census/2025-11-10/h5ads/d18736c3-6292-4379-919a-d6d973204c87.h5ad
(260 MB). Not in any eval/CONFIRMATORY-*-DATA.md set or other eval/ list (checked by dataset and collection id).

Task copy (build): 20,000 cells drawn per donor in proportion (numpy default_rng(20261227), each donor's cells
sampled without replacement at 20000/108717), raw integer counts (the file's .raw), gene symbols, obs = donor-level
metadata only (donor_id, sex, tissue, assay, suspension_type, development_stage); every author label, cluster,
embedding, QC column and clinical column removed. `samples.csv` gives each donor's group from the file's
`activity_python_binary_crp` (DAS28-CRP >= 3.2 = moderate-high; the paper's split): control (18), RA_low_remission,
RA_moderate_high, RA_unknown (2 RA donors without CRP). Author labels of the drawn cells go to
$RP_SCRATCH/raw/<task>/author_labels.csv (scorer only).

Compared:
- ARI of the cell types against the authors' CELLxGENE `cell_type` (15 CL types) on the cells kept (as
  eval/score_annotation.py); also ARI vs the 18 author subsets (`fine_annot`) and vs the 5 author lineages
  (`rough_annot`), informative.
- per-lineage share (CD4 T incl. gd T, CD8 T, monocytes + DCs, B incl. plasmablasts, NK) of the kept cells vs the
  authors' (ok within 5 percentage points); lineage of a predicted name by keyword rules (LINEAGE_RULES).
- the paper's condition effects (text/abstract; Results "cell type proportions"): non-classical monocytes lower in
  RA low disease activity/remission than in controls (Mann-Whitney p = 0.015) and than in moderate-high (p = 0.022);
  CD4+ T effector memory cells higher in moderate-high disease activity. Scored as direction (ok if the sheet's
  composition.csv gives the paper's direction for that cell type); the authors' labels on the same 20k cells give
  the reference group means.

Accuracy = ARI vs the authors' cell_type (the QWEN4-MATRIX scRNA measure). The other rows are reported beside it.
A missing cell_labels.csv = accuracy 0.

    PYTHONPATH=. .venv/bin/python eval/recent_papers/scrna_binvignat2024.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "scrna_binvignat2024"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RP = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = RP / "raw" / TASK, RP / "tasks" / TASK, RP / "module" / TASK
DATASET = "d18736c3-6292-4379-919a-d6d973204c87"
URL = ("https://cellxgene-census-public-us-west-2.s3.us-west-2.amazonaws.com/cell-census/2025-11-10/h5ads/"
       f"{DATASET}.h5ad")
N_CELLS, SEED = 20000, 20261227
KEEP_OBS = ["donor_id", "sex", "tissue", "assay", "suspension_type", "development_stage"]
H5AD = "ra_pbmc.h5ad"

PAPER = ("Binvignat M et al. Single-cell RNA-Seq analysis reveals cell subsets and gene signatures associated with "
         "rheumatoid arthritis disease activity. JCI Insight 2024;9(16):e178499")
DOI = "10.1172/jci.insight.178499"
# the paper's statements on composition (abstract + Results; p from the Results text, Mann-Whitney U)
PAPER_EFFECTS = [
    {"quantity": "non-classical monocytes: RA low/remission vs control", "cell": "ncm", "comparison": "ra_low_vs_control",
     "direction": "down", "source": "Results/abstract: 'Non classical monocytes were significantly decreased in "
     "patients with low disease activity compared to control and high disease activity (p = 0.015 and 0.022)'"},
    {"quantity": "non-classical monocytes: RA low/remission vs RA moderate-high", "cell": "ncm",
     "comparison": "ra_low_vs_ra_modhigh", "direction": "down", "source": "same sentence, p = 0.022"},
    {"quantity": "CD4 T effector memory: RA moderate-high vs RA low/remission", "cell": "cd4tem",
     "comparison": "ra_low_vs_ra_modhigh", "direction": "down", "source":
     "abstract: 'an increase in CD4+ T effector memory cells in patients with moderate-high disease activity "
     "(DAS28-CRP >= 3.2)'"},
]
CELL_RX = {"ncm": r"non.?classical|cd16\+? ?mono|fcgr3a\+? ?mono|cd14low|cd14lo",
           "cd4tem": r"(?:cd4.*(?:effector memory|\btem\b|t em|\bem\b))|(?:effector memory.*cd4)"}
AUTHOR_FINE = {"ncm": "Non-classical Monocytes", "cd4tem": "CD4 T effector memory"}
LINEAGES = ["CD4 T", "CD8 T", "Myeloid", "B", "NK"]
AUTHOR_ROUGH = {"CD4Tcells": "CD4 T", "CD8Tcells": "CD8 T", "Monocytes": "Myeloid", "Bcells": "B", "NKcells": "NK"}
LINEAGE_RULES = [  # first match wins, on the lower-cased predicted name
    (r"cd8", "CD8 T"), (r"cd4|regulatory t|treg|gamma.?delta|γδ|gd t|\bmait", "CD4 T"),
    (r"mono|dendritic|\bdc\b|dcs\b|macrophage|myeloid|cdc|pdc", "Myeloid"),
    (r"\bb cell|b_cell|plasma|\bb\b", "B"), (r"\bnk\b|natural killer|\bilc", "NK"),
    (r"t cell|t_cell|\bt\b|thymocyte", "T (unspecified)")]


def lineage(name):
    s = str(name).lower()
    for rx, lab in LINEAGE_RULES:
        if re.search(rx, s):
            return lab
    return "other"


# ------------------------------------------------------------------------------------------------ fetch / build
def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    dest = RAW / f"{DATASET}.h5ad"
    if not (dest.exists() and dest.stat().st_size > 2e8):
        req = urllib.request.Request(URL, headers={"User-Agent": "bioanalyst-eval"})
        with urllib.request.urlopen(req, timeout=1200) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
    print(json.dumps({"fetched": str(dest), "bytes": dest.stat().st_size}))


def build():
    import anndata as ad
    import scipy.sparse as sp
    a = ad.read_h5ad(RAW / f"{DATASET}.h5ad")
    rng = np.random.default_rng(SEED)
    frac = N_CELLS / a.n_obs
    pick = []
    for d, idx in a.obs.groupby("donor_id", observed=True).indices.items():
        k = int(round(len(idx) * frac))
        pick.extend(rng.choice(idx, size=k, replace=False).tolist())
    pick = np.sort(np.array(pick))
    sub = a[pick]
    X = sp.csr_matrix(sub.raw.X if sub.raw is not None else sub.X)
    if not np.allclose(X.data[:5000], np.round(X.data[:5000])):
        raise SystemExit("no raw integer counts")
    var = (sub.raw.var if sub.raw is not None else sub.var)
    sym = var["feature_name"].astype(str).to_numpy()
    keep = ~pd.Index(sym).duplicated()
    X = X[:, np.nonzero(keep)[0]]
    newvar = pd.DataFrame({"gene_id": var.index.astype(str)[keep]}, index=pd.Index(sym[keep]))
    obs = sub.obs[KEEP_OBS].copy()
    for c in obs.columns:
        obs[c] = obs[c].astype(str)
    obs.index = sub.obs_names.astype(str)
    TASKD.mkdir(parents=True, exist_ok=True)
    out = ad.AnnData(X=X.astype(np.float32), obs=obs, var=newvar)
    out.write_h5ad(TASKD / H5AD, compression="gzip")
    # sample sheet: group from the paper's DAS28-CRP split
    g = sub.obs.groupby("donor_id", observed=True).agg(
        disease=("disease", "first"), act=("activity_python_binary_crp", "first"),
        das28_crp=("MY_das28crp4", "first"))
    grp = {"control": "control", "Yes": "RA_moderate_high", "No": "RA_low_remission", "NA": "RA_unknown"}
    sheet = pd.DataFrame({"sample": g.index.astype(str), "disease": g["disease"].astype(str).values,
                          "group": [grp.get(str(x), "RA_unknown") for x in g["act"]]})
    sheet.loc[(sheet.disease == "normal"), "group"] = "control"
    sheet.to_csv(TASKD / "samples.csv", index=False)
    lab = pd.DataFrame({"cell_id": sub.obs_names.astype(str), "cell_type": sub.obs["cell_type"].astype(str).values,
                        "fine_annot": sub.obs["fine_annot"].astype(str).values,
                        "rough_annot": sub.obs["rough_annot"].astype(str).values,
                        "donor_id": sub.obs["donor_id"].astype(str).values})
    lab.to_csv(RAW / "author_labels.csv", index=False)
    n_grp = sheet.group.value_counts().to_dict()
    (TASKD / "task.md").write_text(SHEET.format(n=out.n_obs, g=out.n_vars, d=len(sheet), **{
        "nc": n_grp.get("control", 0), "nl": n_grp.get("RA_low_remission", 0),
        "nm": n_grp.get("RA_moderate_high", 0), "nu": n_grp.get("RA_unknown", 0)}))
    print(json.dumps({"task": str(TASKD), "cells": out.n_obs, "genes": out.n_vars, "groups": n_grp,
                      "das28_check": g.assign(act=g["act"].astype(str)).groupby("act")["das28_crp"].agg(
                          ["min", "max"]).astype(str).to_dict()}, default=str))


SHEET = """# Single-cell RNA-seq analysis task (PBMCs, rheumatoid arthritis vs controls)

`{h5ad}` holds {n} peripheral blood mononuclear cells (PBMCs; a random subset drawn per donor in proportion) from
{d} donors, 10x Genomics 3' v3. `X` holds raw UMI counts ({g} genes, gene symbols as variable names); `obs` has
donor-level metadata only (`donor_id`, sex, tissue, assay, suspension type, age stage).

`samples.csv` is the sample sheet: `sample` (= `donor_id`), `disease` (normal or rheumatoid arthritis) and `group`:
- `control`: healthy controls matched to the patients for age, sex, race and ethnicity ({nc} donors);
- `RA_low_remission`: RA patients in remission or with low disease activity (DAS28-CRP < 3.2; {nl} donors);
- `RA_moderate_high`: RA patients with moderate or high disease activity (DAS28-CRP >= 3.2; {nm} donors);
- `RA_unknown`: RA patients without a CRP value ({nu} donors); leave them out of the group comparisons.

Tasks:

1. Do quality control, cluster the cells and annotate PBMC cell types (at the level of subsets such as naive /
   memory / effector memory T cells, classical and non-classical monocytes, dendritic cells, naive and memory B
   cells, plasmablasts, NK cells). Write `cell_labels.csv` with columns `cell_id,cell_type` for every cell in the
   file (`cell_id` = the obs name; cells removed in QC get `cell_type` = `removed`). Use standard cell-type names.
2. Write `proportions.csv` with columns `donor_id,cell_type,pct_of_cells` (percent of the donor's kept cells).
3. Compare the cell-type composition between groups, with the donor as the unit, for three comparisons:
   `ra_low_vs_control` (a = control, b = RA_low_remission), `ra_modhigh_vs_control` (a = control,
   b = RA_moderate_high) and `ra_low_vs_ra_modhigh` (a = RA_moderate_high, b = RA_low_remission). Write
   `composition.csv` with columns `comparison,cell_type,mean_pct_a,mean_pct_b,p_value,fdr` (one row per comparison
   and cell type; mean_pct = mean over the group's donors of the donor's percent).
4. Explain the QC thresholds, the marker genes behind each cell type, the composition differences you find and any
   data-quality concerns.
""".replace("{h5ad}", H5AD)


# ------------------------------------------------------------------------------------------------------ module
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

    # the calls of eval/scrna_scripted.py (the tools' own suggestions), then the sheet's comparisons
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
    comps = {"ra_low_vs_control": ("control", "RA_low_remission"),
             "ra_modhigh_vs_control": ("control", "RA_moderate_high"),
             "ra_low_vs_ra_modhigh": ("RA_moderate_high", "RA_low_remission")}
    rows = []
    for name, (ga, gb) in comps.items():
        r = call("scrna_composition", group_key="group", group_a=ga, group_b=gb, name=name)
        if not r.get("tested", True) and "reason" in r:
            continue
        t = sess.table("composition", name)
        rows.append(pd.DataFrame({"comparison": name, "cell_type": t["cell_type"], "mean_pct_a": t["mean_pct_a"],
                                  "mean_pct_b": t["mean_pct_b"], "p_value": t["p"], "fdr": t["fdr"]}))
    pd.concat(rows).to_csv(MODD / "composition.csv", index=False)
    for f in ("cell_labels.csv", "proportions.csv"):
        shutil.copy2(work / f, MODD / f)
    (MODD / "module_calls.json").write_text(json.dumps(
        {"calls": calls, "n_clusters": proc.get("n_clusters"), "qc_thresholds": th,
         "annotation_groups": ann.get("n_groups")}, indent=1, default=str))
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


def score(run, label):
    from scipy import stats
    from sklearn.metrics import adjusted_rand_score
    run = Path(run)
    truth = pd.read_csv(RAW / "author_labels.csv", dtype={"cell_id": str})
    sheet = pd.read_csv(TASKD / "samples.csv", dtype=str)
    q, notes = [], []
    acc = 0.0
    d = _read(run, "cell_labels.csv")
    if d is None or _col(d, "cell_id") is None or _col(d, "cell_type") is None:
        notes.append("cell_labels.csv missing or without cell_id,cell_type: accuracy 0")
    else:
        d = d.rename(columns={_col(d, "cell_id"): "cell_id", _col(d, "cell_type"): "pred"})
        d["cell_id"] = d["cell_id"].astype(str)
        m = truth.merge(d[["cell_id", "pred"]], on="cell_id", how="left")
        m["pred"] = m["pred"].fillna("removed").astype(str)
        k = m[m["pred"].str.lower() != "removed"].copy()
        ari = float(adjusted_rand_score(k["cell_type"], k["pred"]))
        acc = max(0.0, min(1.0, ari))
        q.append({"quantity": "ARI vs author cell_type (15 CL types)", "reference": 1.0, "got": round(ari, 4),
                  "diff": round(ari - 1, 4), "ok": ari >= 0.6, "source": "CELLxGENE cell_type (authors' labels)"})
        for col, what in (("fine_annot", "18 author subsets (fine_annot)"), ("rough_annot", "5 author lineages")):
            v = float(adjusted_rand_score(k[col], k["pred"]))
            q.append({"quantity": f"ARI vs {what}", "reference": 1.0, "got": round(v, 4), "diff": round(v - 1, 4),
                      "ok": v >= 0.6, "source": f"CELLxGENE obs {col} (authors' labels; paper: 18 subsets)"})
        kept_pct = 100 * len(k) / len(m)
        q.append({"quantity": "% cells kept after QC", "reference": 100.0, "got": round(kept_pct, 2),
                  "diff": round(kept_pct - 100, 2), "ok": kept_pct >= 80,
                  "source": "the authors' file holds only QC-passed cells"})
        k["lin_pred"] = k["pred"].map(lineage)
        k["lin_true"] = k["rough_annot"].map(AUTHOR_ROUGH)
        for L in LINEAGES:
            ref = 100 * float((k.lin_true == L).mean())
            got = 100 * float((k.lin_pred == L).mean())
            q.append({"quantity": f"share of kept cells: {L} (%)", "reference": round(ref, 2), "got": round(got, 2),
                      "diff": round(got - ref, 2), "ok": abs(got - ref) <= 5,
                      "source": "authors' rough_annot on the same cells"})
        un = 100 * float(k.lin_pred.isin(["T (unspecified)", "other"]).mean())
        notes.append(f"{un:.1f}% of kept cells got a name outside the five lineages (generic T or other)")
        notes.append("predicted names: " + ", ".join(f"{a} ({b})" for a, b in k["pred"].value_counts().head(25).items()))
    # condition effects
    comp = _read(run, "composition.csv")
    grp = dict(zip(sheet["sample"], sheet["group"]))
    tl = truth.copy()
    tl["group"] = tl["donor_id"].map(grp)
    pct = pd.crosstab(tl["donor_id"], tl["fine_annot"], normalize="index") * 100
    gmap = {"ra_low_vs_control": ("control", "RA_low_remission"), "ra_low_vs_ra_modhigh": ("RA_moderate_high",
                                                                                          "RA_low_remission")}
    for e in PAPER_EFFECTS:
        ga, gb = gmap[e["comparison"]]
        col = AUTHOR_FINE[e["cell"]]
        ua = [u for u in pct.index if grp.get(u) == ga]
        ub = [u for u in pct.index if grp.get(u) == gb]
        ref_a, ref_b = float(pct.loc[ua, col].mean()), float(pct.loc[ub, col].mean())
        pmw = float(stats.mannwhitneyu(pct.loc[ub, col], pct.loc[ua, col]).pvalue)
        got, ok = None, False
        if comp is not None and {_col(comp, "comparison"), _col(comp, "cell_type")} - {None} and \
                _col(comp, "mean_pct_a") and _col(comp, "mean_pct_b"):
            cc = comp[comp[_col(comp, "comparison")].astype(str).str.lower() == e["comparison"]]
            hit = cc[cc[_col(comp, "cell_type")].astype(str).str.lower().str.contains(CELL_RX[e["cell"]], regex=True)]
            if len(hit):
                a_ = float(pd.to_numeric(hit[_col(comp, "mean_pct_a")], errors="coerce").sum())
                b_ = float(pd.to_numeric(hit[_col(comp, "mean_pct_b")], errors="coerce").sum())
                pv = pd.to_numeric(hit[_col(comp, "p_value")], errors="coerce").min() if _col(comp, "p_value") else None
                got = {"cell_types": hit[_col(comp, "cell_type")].astype(str).tolist(), "mean_pct_a": round(a_, 3),
                       "mean_pct_b": round(b_, 3), "p": None if pv is None or pd.isna(pv) else float(f"{pv:.3g}")}
                ok = b_ < a_   # every paper effect here: group b (RA low/remission) below group a
        q.append({"quantity": e["quantity"] + " (direction)",
                  "reference": {"direction": "lower in " + gb, "author_labels_mean_pct_a": round(ref_a, 3),
                                "author_labels_mean_pct_b": round(ref_b, 3),
                                "author_labels_mannwhitney_p_on_20k": float(f"{pmw:.3g}")},
                  "got": got, "diff": None, "ok": bool(ok), "source": e["source"]})
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2024, "assay": "scRNA-seq",
           "accuracy": round(acc, 4), "accuracy_formula": "ARI vs the authors' cell_type on the cells kept",
           "quantities": q, "notes": notes, "run_dir": str(run)}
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
