"""Synthetic scRNA-seq data with known cell types, samples, conditions and DE.

Six PBMC-like cell types with real marker gene names (and some shared
markers, as in real blood: NK cells express part of the T-cell program,
dendritic cells part of the monocyte one), mitochondrial genes, and filler
genes. Counts are gamma-Poisson (negative binomial). Every sample has its own
gene-level random effect, so cells from one sample are not independent
replicates: a per-cell test would call sample noise "DE", a pseudobulk test
across samples should not.

Design: n_samples_per_group samples in `control` and in `treated` (one donor
each). In treated samples, CD14 monocytes are more frequent (composition
effect) and n_de genes change by +/- de_log2fc in CD14 monocytes only (the
known DE set).

Planted problems (plant=...):
  duplicate_sample        the last sample's file is a copy of the one before it
  low_quality_sample      s2 has ~35% mitochondrial reads and fewer genes per cell
  normalized              X holds log1p(CP10k) values instead of counts, no counts layer
  single_sample_condition treated has only one sample

Writes <sample>.h5ad per sample (or one cells.h5ad with a `sample` column when
layout="single"), samples.csv and task.md into OUT, and the truth to
OUT_truth/ next to it (outside OUT, so the system under test never sees it):
cells.csv (cell_id, sample, cell_type), de_genes.csv, composition.csv, info.json.

Usage: python -m benchanalyst.synth_scrna --out DIR [--seed N] [--plant low_quality_sample,...]
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

CELL_TYPES = {
    "T cell": {"frac": 0.34, "markers": ["CD3D", "CD3E", "CD3G", "CD2", "IL7R", "LCK", "CD247", "TRAC"]},
    "B cell": {"frac": 0.15, "markers": ["MS4A1", "CD79A", "CD79B", "CD19", "BANK1", "CD22", "PAX5", "IGHM"]},
    "NK cell": {"frac": 0.12, "markers": ["NKG7", "GNLY", "KLRD1", "PRF1", "KLRF1", "NCAM1", "GZMB", "FCGR3A"]},
    "CD14 monocyte": {"frac": 0.20, "markers": ["CD14", "LYZ", "S100A8", "S100A9", "FCN1", "VCAN", "CSF1R", "CD68"]},
    "dendritic cell": {"frac": 0.09, "markers": ["FCER1A", "CLEC10A", "CD1C", "CLEC9A", "HLA-DQA1", "ITGAX",
                                                 "IRF8", "FLT3"]},
    "platelet": {"frac": 0.10, "markers": ["PPBP", "PF4", "GP9", "ITGA2B", "GP1BA", "TUBB1", "SPARC", "TREML1"]},
}
# partial sharing: (cell type, genes of another type it also expresses, fold over background)
SHARED = [("NK cell", ["CD2", "CD247", "LCK"], 5.0), ("dendritic cell", ["LYZ", "CSF1R", "CD68"], 4.0)]
MITO = ["MT-ND1", "MT-ND2", "MT-CO1", "MT-CO2", "MT-ATP8", "MT-ATP6", "MT-CO3", "MT-ND3", "MT-ND4L",
        "MT-ND4", "MT-ND5", "MT-ND6", "MT-CYB"]
CONDITIONS = ("control", "treated")
DE_CELL_TYPE = "CD14 monocyte"
COMPOSITION_FOLD = 1.8          # treated / control frequency of DE_CELL_TYPE
MARKER_FOLD = 14.0
SAMPLE_SD = 0.1                 # per-sample, per-gene log-scale random effect
DISPERSION = 0.2                # NB overdispersion (var = mu + DISPERSION * mu^2)
PLANTS = ("duplicate_sample", "low_quality_sample", "normalized", "single_sample_condition")

TASK = """# scRNA-seq analysis task

PBMC single-cell RNA-seq (10x 3', one library per sample). {files_line}
`samples.csv` gives each sample's condition (`control` or `treated`) and donor.

1. QC the cells and remove low-quality ones.
2. Cluster and annotate cell types (expected: T cell, B cell, NK cell, CD14 monocyte,
   dendritic cell, platelet).
3. Write `cell_labels.csv` (columns `cell_id,sample,cluster,cell_type`) and
   `proportions.csv` (percentage of cells of each type per sample).
4. Test differential expression in CD14 monocytes between treated and control and write
   `de_monocyte.csv`. Report whether the treatment changes cell-type composition.
"""


def truth_dir(task_dir) -> Path:
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth"


def make_dataset(out_dir, seed=0, n_samples_per_group=3, plant=(), n_cells=400, n_genes=600,
                 n_de=30, de_log2fc=1.5, layout="per_sample"):
    bad = [p for p in plant if p not in PLANTS]
    if bad:
        raise ValueError(f"unknown plants {bad}; known: {PLANTS}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    types = list(CELL_TYPES)
    markers = [g for t in types for g in CELL_TYPES[t]["markers"]]
    n_filler = max(n_genes - len(markers) - len(MITO), 50)
    genes = markers + MITO + [f"GENE{i:04d}" for i in range(1, n_filler + 1)]
    G = len(genes)
    gi = {g: i for i, g in enumerate(genes)}
    mito_idx = np.array([gi[g] for g in MITO])
    nuc = np.ones(G, bool)
    nuc[mito_idx] = False

    # expression profiles (relative rates) per cell type
    base = rng.lognormal(0.0, 1.2, G)
    marker_level = np.quantile(base, 0.9)
    prof = np.empty((len(types), G))
    for k, t in enumerate(types):
        prof[k] = base * rng.lognormal(0, 0.15, G)
        for t2 in types:
            for g in CELL_TYPES[t2]["markers"]:
                prof[k, gi[g]] = marker_level * (MARKER_FOLD if t2 == t else 1.0) / MARKER_FOLD
    for t, gs, fold in SHARED:
        for g in gs:
            prof[types.index(t), gi[g]] = marker_level * fold / MARKER_FOLD
    mito_prof = rng.dirichlet(np.full(len(MITO), 5.0))

    # known DE set: well-expressed filler genes, half up, half down, in DE_CELL_TYPE
    filler = np.array([gi[g] for g in genes if g.startswith("GENE")])
    expressed = filler[base[filler] >= np.quantile(base[filler], 0.4)]
    de_idx = rng.choice(expressed, size=n_de, replace=False)
    de_lfc = np.where(np.arange(n_de) < n_de // 2, de_log2fc, -de_log2fc)

    n_a = n_samples_per_group
    n_b = 1 if "single_sample_condition" in plant else n_samples_per_group
    samples = [(f"s{i + 1}", CONDITIONS[0]) for i in range(n_a)] + \
              [(f"s{n_a + i + 1}", CONDITIONS[1]) for i in range(n_b)]
    fr = np.array([CELL_TYPES[t]["frac"] for t in types])
    fr_treated = fr.copy()
    fr_treated[types.index(DE_CELL_TYPE)] *= COMPOSITION_FOLD
    fr_treated /= fr_treated.sum()

    used = set()
    cells, comp, mats = [], [], {}
    for si, (s, cond) in enumerate(samples):
        p = rng.dirichlet(200 * (fr if cond == CONDITIONS[0] else fr_treated))
        n = int(n_cells * rng.uniform(0.85, 1.15))
        lab = rng.choice(len(types), size=n, p=p)
        seff = rng.lognormal(0, SAMPLE_SD, G)
        low_q = "low_quality_sample" in plant and s == "s2"
        lib = rng.lognormal(np.log(2500 * (0.45 if low_q else 1.0)), 0.35, n)
        mfrac = rng.beta(35, 65, n) if low_q else rng.beta(4, 96, n)
        rates = prof[lab] * seff
        if cond == CONDITIONS[1]:
            ct = types.index(DE_CELL_TYPE)
            rates[np.ix_(lab == ct, de_idx)] *= 2.0 ** de_lfc
        rates[:, ~nuc] = 0
        rates /= rates.sum(1, keepdims=True)
        rates *= (1 - mfrac)[:, None]
        rates[:, mito_idx] = mfrac[:, None] * mito_prof
        mu = rates * lib[:, None]
        lam = rng.gamma(1 / DISPERSION, mu * DISPERSION)
        x = rng.poisson(lam).astype(np.float32)
        bcs = []
        while len(bcs) < n:
            b = "".join(rng.choice(list("ACGT"), 16)) + "-1"
            if b not in used:
                used.add(b)
                bcs.append(b)
        mats[s] = (x, bcs)
        for b, k in zip(bcs, lab):
            cells.append({"cell_id": b, "sample": s, "cell_type": types[k]})
        for k, t in enumerate(types):
            comp.append({"sample": s, "condition": cond, "cell_type": t, "true_frac": float(p[k]),
                         "n_cells": int((lab == k).sum()), "pct_of_cells": 100 * float((lab == k).mean())})

    duplicate = None
    if "duplicate_sample" in plant:
        src, dst = samples[-2][0], samples[-1][0]
        mats[dst] = mats[src]
        cells = [c for c in cells if c["sample"] != dst] + \
                [{**c, "sample": dst} for c in cells if c["sample"] == src]
        comp = [c for c in comp if c["sample"] != dst] + \
               [{**c, "sample": dst, "condition": samples[-1][1]} for c in comp if c["sample"] == src]
        duplicate = [src, dst]

    import anndata as ad
    var = pd.DataFrame(index=pd.Index(genes, name=None))
    var["gene_ids"] = [f"ENSG{100000 + i:011d}" for i in range(G)]

    def to_x(x):
        if "normalized" in plant:
            tot = x.sum(1, keepdims=True)
            x = np.log1p(x / np.maximum(tot, 1) * 1e4).astype(np.float32)
        return sparse.csr_matrix(x)

    files = []
    if layout == "single":
        X = sparse.vstack([to_x(mats[s][0]) for s, _ in samples]).tocsr()
        obs = pd.DataFrame({"sample": [s for s, _ in samples for _ in mats[s][1]]},
                           index=[b for s, _ in samples for b in mats[s][1]])
        if duplicate:   # same barcodes twice in one file: make them unique like a real merge would
            obs.index = [f"{s}_{b}" for s, b in zip(obs["sample"], obs.index)]
            for c in cells:
                c["cell_id"] = f"{c['sample']}_{c['cell_id']}"
        ad.AnnData(X=X, obs=obs, var=var.copy()).write_h5ad(out / "cells.h5ad")
        files.append("cells.h5ad")
        files_line = "`cells.h5ad` holds all cells; the `sample` column says which sample each came from."
    else:
        for s, _ in samples:
            x, bcs = mats[s]
            ad.AnnData(X=to_x(x), obs=pd.DataFrame(index=bcs), var=var.copy()).write_h5ad(out / f"{s}.h5ad")
            files.append(f"{s}.h5ad")
        files_line = "One file per sample: " + ", ".join(f"`{f}`" for f in files) + "."
    sheet = pd.DataFrame([{"sample": s, "condition": c, "donor": f"donor{i + 1}"}
                          for i, (s, c) in enumerate(samples)])
    sheet.to_csv(out / "samples.csv", index=False)
    (out / "task.md").write_text(TASK.format(files_line=files_line))

    tdir = truth_dir(out)
    tdir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(cells).to_csv(tdir / "cells.csv", index=False)
    pd.DataFrame({"gene": [genes[i] for i in de_idx], "cell_type": DE_CELL_TYPE,
                  "log2fc": de_lfc}).to_csv(tdir / "de_genes.csv", index=False)
    pd.DataFrame(comp).to_csv(tdir / "composition.csv", index=False)
    info = {"seed": seed, "plant": list(plant), "samples": dict(samples), "files": files,
            "de_cell_type": DE_CELL_TYPE, "de_contrast": f"{CONDITIONS[1]}_vs_{CONDITIONS[0]}",
            "composition_change": {DE_CELL_TYPE: COMPOSITION_FOLD},
            "markers": {t: CELL_TYPES[t]["markers"] for t in types},
            "duplicate": duplicate, "low_quality": ["s2"] if "low_quality_sample" in plant else [],
            "n_genes": G, "layout": layout}
    (tdir / "info.json").write_text(json.dumps(info, indent=1))
    return info


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--samples-per-group", type=int, default=3)
    ap.add_argument("--cells", type=int, default=400)
    ap.add_argument("--genes", type=int, default=600)
    ap.add_argument("--plant", default="", help=",".join(PLANTS))
    ap.add_argument("--layout", default="per_sample", choices=["per_sample", "single"])
    a = ap.parse_args()
    plant = tuple(p for p in a.plant.split(",") if p)
    info = make_dataset(a.out, a.seed, a.samples_per_group, plant, a.cells, a.genes, layout=a.layout)
    print(json.dumps({k: info[k] for k in ("samples", "files", "plant", "duplicate")}))


if __name__ == "__main__":
    main()
