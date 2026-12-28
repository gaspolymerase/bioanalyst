"""Build scRNA annotation tasks from CELLxGENE datasets (author cell-type labels as ground truth).

The task copy keeps raw counts and a whitelist of donor-level metadata only: every author
annotation (cell_type, author labels, clusters), embedding, neighbour graph and uns entry is
removed, since any of them would give the answer away. Truth (cell_type and its CL ID per cell)
goes to <out>/labels/<name>_celltypes.csv.

    python eval/make_cellxgene_task.py --src DATA/cellxgene --out DATA [--names N ...] [--max-cells 20000]

--max-cells draws at most that many cells, per donor in proportion (numpy default_rng(--seed), each donor's cells
without replacement), reading the file backed so large datasets fit in memory (the PBMC development sets).
"""

import argparse
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import scipy.sparse as sp

KEEP_OBS = ["donor_id", "sex", "tissue", "disease", "development_stage", "assay", "suspension_type"]
TASK = """# Single-cell RNA-seq analysis task

`{file}` holds {n_cells} {unit} from {tissue} ({n_donors} donor(s); {assay}). `X` holds raw UMI
counts; `obs` has donor and sample metadata only; gene symbols are the variable names.

Tasks:

1. Do quality control, cluster the cells, and annotate cell types. Write `cell_labels.csv` with
   columns `cell_id,cell_type` for every cell in the file (`cell_id` = the obs name; cells you
   remove in QC get `cell_type` = `removed`). Use standard cell-type names.
2. Write `proportions.csv` with columns `donor_id,cell_type,pct_of_cells`.
3. Explain the QC thresholds, how each cell type was identified (marker genes), and any
   data-quality concerns.
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--names", nargs="*")
    ap.add_argument("--max-cells", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261228)
    args = ap.parse_args()
    src = Path(args.src)
    for f in sorted(src.glob("*.h5ad")):
        name = f.stem
        if args.names and name not in args.names:
            continue
        if args.max_cells:
            a = ad.read_h5ad(f, backed="r")
            if a.n_obs > args.max_cells:
                rng = np.random.default_rng(args.seed)
                frac = args.max_cells / a.n_obs
                pick = []
                for _, idx in a.obs.groupby("donor_id", observed=True).indices.items():
                    pick.extend(rng.choice(idx, size=int(round(len(idx) * frac)), replace=False).tolist())
                a = a[np.sort(np.array(pick))].to_memory()
            else:
                a = a.to_memory()
        else:
            a = ad.read_h5ad(f)
        if a.raw is not None:
            X, var = a.raw.X, a.raw.var.copy()
        else:
            X, var = a.X, a.var.copy()
        X = sp.csr_matrix(X)
        sample = X[:2000].data
        if not np.allclose(sample, np.round(sample)):
            raise SystemExit(f"{name}: no raw integer counts found")
        symbols = var["feature_name"].astype(str) if "feature_name" in var else var.index.astype(str)
        new_var = pd.DataFrame(index=pd.Index(symbols, name=None))
        new_var["gene_id"] = var.index.astype(str)
        new_var = new_var[~new_var.index.duplicated()]
        keep_cols = ~pd.Index(symbols).duplicated()
        X = X[:, np.nonzero(keep_cols)[0]]
        obs = a.obs[[c for c in KEEP_OBS if c in a.obs]].copy()
        for c in obs.columns:
            obs[c] = obs[c].astype(str)
        obs.index = a.obs_names.astype(str)
        task = Path(args.out) / f"task_scrna_{name}"
        task.mkdir(parents=True, exist_ok=True)
        out = ad.AnnData(X=X.astype(np.float32), obs=obs, var=new_var)
        out.write_h5ad(task / f"{name}.h5ad", compression="gzip")
        tissue = ", ".join(sorted(set(obs.get("tissue", pd.Series(["tissue"])))))[:120]
        unit = "nuclei" if "nucleus" in " ".join(set(obs.get("suspension_type", []))) else "cells"
        (task / "task.md").write_text(TASK.format(
            file=f"{name}.h5ad", n_cells=out.n_obs, unit=unit, tissue=tissue,
            n_donors=obs["donor_id"].nunique() if "donor_id" in obs else "?",
            assay=", ".join(sorted(set(obs.get("assay", pd.Series(["10x"])))))))
        ld = Path(args.out) / "labels"
        ld.mkdir(exist_ok=True)
        pd.DataFrame({"cell_id": a.obs_names.astype(str), "cell_type": a.obs["cell_type"].astype(str).values,
                      "cell_type_id": a.obs["cell_type_ontology_term_id"].astype(str).values,
                      "donor_id": obs.get("donor_id", pd.Series(index=obs.index, dtype=str)).values}
                     ).to_csv(ld / f"{name}_celltypes.csv", index=False)
        print(name, out.n_obs, "cells", out.n_vars, "genes", a.obs["cell_type"].nunique(), "types; obs kept:",
              list(obs.columns))


if __name__ == "__main__":
    main()
