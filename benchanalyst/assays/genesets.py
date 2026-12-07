"""Gene-set analysis against gene sets the user supplies (GMT files): over-representation (ORA) and pre-ranked GSEA.

No gene-set collection is bundled: the licences of the big ones differ (KEGG's does not allow redistribution; MSigDB
is CC BY 4.0 for most collections but some, e.g. KEGG-derived sets, carry their source's terms; GO is CC BY 4.0).
Download the GMT you are allowed to use and put it in the data folder:

- MSigDB (https://www.gsea-msigdb.org/gsea/msigdb): Hallmark (h.all.v*.symbols.gmt), GO (c5.go.*), Reactome
  (c2.cp.reactome.*); human gene symbols, and the mouse collections (MH, M2, M5) for mouse symbols.
- GO directly: build a GMT from the Gene Ontology annotation (http://geneontology.org, GAF files) or Bioconductor's
  org.*.eg.db (msigdbr in R writes MSigDB as a table).
- Reactome (https://reactome.org/download-data, "ReactomePathways.gmt", CC BY 4.0) .

    read_gmt(path) -> {set name: {"description", "genes"}}
    ora(sig, universe, sets, min_size, max_size) -> DataFrame (hypergeometric p, BH FDR, overlap genes)
    gsea_preranked(ranks, sets, n_perm, seed) -> (DataFrame, {set: running score}) (Subramanian et al. 2005)
"""

import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from .omics_de import bh


class GeneSetError(ValueError):
    pass


def read_gmt(path):
    """A GMT file: one set per line, name<TAB>description<TAB>gene<TAB>gene..."""
    out = {}
    for line in Path(path).read_text(errors="replace").splitlines():
        parts = [p.strip() for p in line.rstrip("\n").split("\t")]
        if len(parts) < 3 or not parts[0]:
            continue
        genes = [g for g in parts[2:] if g]
        if genes:
            out[parts[0]] = {"description": parts[1], "genes": list(dict.fromkeys(genes))}
    if not out:
        raise GeneSetError(f"{Path(path).name} has no gene sets (GMT: name, description, then genes, tab-separated)")
    return out


def _key(g):
    return str(g).strip().upper()


def match_rate(genes, sets):
    """Share of the gene sets' genes that appear among `genes` (case-insensitive): a low rate means the identifiers
    differ (Ensembl vs symbols, human vs mouse)."""
    have = {_key(g) for g in genes}
    allg = {_key(g) for s in sets.values() for g in s["genes"]}
    return len(have & allg) / max(len(allg), 1), len(have & allg)


def ora(sig, universe, sets, min_size=10, max_size=500):
    """Over-representation of the significant genes in each set: hypergeometric test (one-sided, enrichment) within
    the universe (the genes tested), BH FDR over the sets tested."""
    uni = list(dict.fromkeys(_key(g) for g in universe))
    U = set(uni)
    S = {_key(g) for g in sig} & U
    N, n = len(U), len(S)
    rows = []
    for name, st in sets.items():
        members = {_key(g) for g in st["genes"]} & U
        K = len(members)
        if K < min_size or K > max_size:
            continue
        hit = sorted(S & members)
        k = len(hit)
        p = float(stats.hypergeom.sf(k - 1, N, K, n)) if k > 0 else 1.0
        rows.append({"set": name, "size": K, "overlap": k, "expected": K * n / N if N else np.nan,
                     "fold_enrichment": (k / (K * n / N)) if N and n and K else np.nan, "p": p,
                     "genes": ",".join(hit[:50])})
    df = pd.DataFrame(rows, columns=["set", "size", "overlap", "expected", "fold_enrichment", "p", "genes"])
    df["fdr"] = bh(df["p"].to_numpy()) if len(df) else []
    return df.sort_values(["p", "set"]).reset_index(drop=True), {"universe": N, "significant": n}


def _es_curve(pos, w, N):
    """Running enrichment score for one set: pos = sorted 0-based positions of its genes in the ranking, w their
    weights |r|. Returns (ES, curve over all N positions)."""
    hit = np.zeros(N)
    hit[pos] = w / w.sum()
    miss = np.full(N, 1.0 / (N - len(pos)))
    miss[pos] = 0
    curve = np.cumsum(hit - miss)
    i = int(np.argmax(np.abs(curve)))
    return float(curve[i]), curve


def _es_many(P, W, N):
    """ES of many sets of one size at once: P (n_sets x k) sorted positions, W their weights."""
    k = P.shape[1]
    cum = np.cumsum(W, 1) / W.sum(1, keepdims=True)
    miss_before = (P - np.arange(k)[None, :]) / (N - k)
    top = cum - miss_before                                  # at each hit, after it
    bottom = (cum - W / W.sum(1, keepdims=True)) - miss_before   # just before each hit
    mx, mn = top.max(1), bottom.min(1)
    return np.where(np.abs(mx) >= np.abs(mn), mx, mn)


def gsea_preranked(ranks, sets, n_perm=1000, seed=0, min_size=15, max_size=500, weight=1.0):
    """Pre-ranked GSEA (Subramanian et al. 2005): genes sorted by the ranking statistic (e.g. the moderated t), the
    weighted Kolmogorov-Smirnov running sum (weight |r|^1) for each set, a null from random gene sets of the same size
    (n_perm, fixed seed: GSEAPreranked's gene-set permutation), NES = ES / mean of the same-signed null ESs, nominal
    p = share of same-signed null ESs at least as extreme, and BH FDR over the sets. ranks: pandas Series gene ->
    statistic (NaN dropped). Returns (table, {set: running-score curve}, ordered genes)."""
    r = pd.Series(ranks, dtype=float).dropna()
    r.index = [_key(g) for g in r.index]
    r = r[~r.index.duplicated()].sort_values(ascending=False)
    genes = list(r.index)
    N = len(genes)
    if N < 50:
        raise GeneSetError("fewer than 50 ranked genes: too few for GSEA")
    w_all = np.abs(r.to_numpy()) ** weight
    pos_of = {g: i for i, g in enumerate(genes)}
    rng = np.random.default_rng(seed)
    null_by_k = {}
    rows, curves = [], {}
    for name, st in sets.items():
        pos = np.array(sorted({pos_of[_key(g)] for g in st["genes"] if _key(g) in pos_of}), int)
        k = len(pos)
        if k < min_size or k > max_size:
            continue
        w = w_all[pos]
        if w.sum() == 0:
            continue
        es, curve = _es_curve(pos, w, N)
        if k not in null_by_k:
            P = np.sort(np.argsort(rng.random((n_perm, N)), axis=1)[:, :k], axis=1) if N <= 4000 else \
                np.sort(np.array([rng.choice(N, k, replace=False) for _ in range(n_perm)]), axis=1)
            null_by_k[k] = _es_many(P, w_all[P], N)
        null = null_by_k[k]
        same = null[null >= 0] if es >= 0 else null[null < 0]
        if len(same) == 0:
            continue
        nes = es / abs(same.mean())
        p = (np.sum(same >= es) + 1) / (len(same) + 1) if es >= 0 else (np.sum(same <= es) + 1) / (len(same) + 1)
        peak = int(np.argmax(np.abs(curve)))
        lead = [genes[i] for i in pos if (i <= peak if es >= 0 else i >= peak)]
        rows.append({"set": name, "size": k, "es": es, "nes": nes, "p": float(p), "leading_edge_n": len(lead),
                     "leading_edge": ",".join(lead[:30])})
        curves[name] = curve
    df = pd.DataFrame(rows, columns=["set", "size", "es", "nes", "p", "leading_edge_n", "leading_edge"])
    df["fdr"] = bh(df["p"].to_numpy()) if len(df) else []
    df = df.sort_values(["p", "set"]).reset_index(drop=True)
    return df, curves, genes, r.to_numpy()


def curve_table(curve, genes, ranks, members, max_points=600):
    """A running-score curve thinned for storing and drawing, with the set's hit positions and the ranking metric."""
    N = len(curve)
    keep = np.unique(np.concatenate([np.linspace(0, N - 1, min(N, max_points)).astype(int),
                                     [int(np.argmax(np.abs(curve)))]]))
    mem = {_key(g) for g in members}
    hits = np.array([g in mem for g in genes])
    return pd.DataFrame({"position": keep, "running_es": curve[keep], "metric": np.asarray(ranks)[keep]}), \
        np.where(hits)[0]


def leading(genes, n=10):
    return [g for g in str(genes or "").split(",") if g][:n]


def sig_genes(table, fdr=0.05, direction=None, col="fdr"):
    t = table[table[col] < fdr]
    if direction == "up":
        t = t[t["log2fc"] > 0]
    elif direction == "down":
        t = t[t["log2fc"] < 0]
    return list(t["feature"])


def fmt_p(p):
    return None if p is None or not math.isfinite(p) else float(f"{p:.3g}")
