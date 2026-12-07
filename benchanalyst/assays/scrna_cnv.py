"""Copy-number signal of scRNA-seq clusters (inferCNV-style), to tell malignant from normal cells in tumour samples.

Malignant cells of carcinomas carry arm-level copy-number gains and losses; expression of the genes on a gained arm
goes up a little, on a lost arm down (Patel et al. 2014, Science 344:1396; Tirosh et al. 2016, Science 352:189; inferCNV
of the Trinity CTAT project; Taylor et al. 2018, Cancer Cell 33:676 for how common arm-level changes are). This module
measures that per part of a cluster (its cells from one sample: a tumour clone belongs to one patient):

- genes are placed on chromosome arms (GRCh38 positions, `gene_positions_grch38.tsv.gz`; centromeres below); X and Y
  are left out (they differ between donors, not between normal and malignant cells);
- normal reference cells: clusters of immune, endothelial, mural or fibroblast lineage (their lineage markers in >= 50%
  of the cells), and cells from samples whose metadata say normal, in clusters made mostly of such cells;
- for a part and each reference group: the difference of mean log expression on the genes both detect in >= DET_MIN of
  their cells (commonly expressed genes; a cell type's own programme, which the reference does not express, stays
  out), centred on its median; per arm, the median difference over the arm's genes (a few highly expressed genes of
  one programme do not move a median; a copy-number change moves all genes of the arm);
- an arm's value is the one closest to zero over the reference groups when they agree in sign, else 0 (a change must
  set the part apart from every normal cell type: inferCNV's reference band, per arm);
- an arm is changed when its value is at least the event threshold: EVENT_FLOOR, or EVENT_REF_FACTOR x the 95th
  percentile of the largest arm value of the reference cells' own parts (the dataset's normal variation) if higher;
- a part has a clear copy-number signal with >= PART_EVENTS changed arms, or one arm at twice the threshold (for parts
  smaller than REF_PART_MIN cells the threshold is scaled by sqrt(REF_PART_MIN / n): their medians are noisier);
- a cluster is called malignant only when the sample metadata say tumour for most of its cells (TUMOUR_SHARE), it is
  not of a reference lineage nor mainly of an immune sub-lineage (plasma cells carry little CD45), the parts tested hold
  at least half its cells, and parts with a clear signal hold at least CLUSTER_SHARE of them.

The thresholds come from published practice and the reference cells of the same dataset, not from evaluation labels.
They were checked for specificity on normal tissue: run as if tumour, no cluster of the ten normal development and seen
datasets with candidate clusters (lung alveolus, kidney, fetal kidney, skin, liver, dental pulp, ureter, eye, heart,
tendon) was called (eval/SCRNA-DIAGNOSIS-4.md).

`profile()` gives the per-cell, windowed inferCNV picture (relative expression smoothed over WINDOW genes along each
chromosome, centred per cell) for the heatmap; the calls use the part statistics above.
"""

import gzip
import re
import warnings
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

POSITIONS_FILE = Path(__file__).with_name("gene_positions_grch38.tsv.gz")
POSITIONS_SOURCE = ("Ensembl release 110 (GRCh38.p14; = GENCODE 44), protein-coding genes on chromosomes 1-22, X, Y, "
                    "from Ensembl BioMart (jul2023.archive.ensembl.org); Ensembl data are free to use without "
                    "restriction")
# centromere midpoints, GRCh38, Mb (UCSC hg38 cytoBand 'acen' bands); arms are p (before) and q (after)
CENTROMERE_MB = {"1": 123.4, "2": 93.9, "3": 90.9, "4": 50.0, "5": 48.8, "6": 59.8, "7": 60.1, "8": 45.2, "9": 43.0,
                 "10": 39.8, "11": 53.4, "12": 35.5, "13": 17.7, "14": 17.2, "15": 19.0, "16": 36.8, "17": 25.1,
                 "18": 18.5, "19": 26.2, "20": 28.1, "21": 12.0, "22": 15.0}
AUTOSOMES = [str(i) for i in range(1, 23)]
DET_MIN = 0.1           # commonly expressed: detected in >= 10% of the part's and of the reference group's cells
ARM_MIN_GENES = 20      # arms with fewer such genes get no value
PART_MIN = 20           # cells of one cluster from one sample tested together
REF_PART_MIN = 50       # reference parts this large set the dataset's normal variation
REF_GROUP_MIN = 20      # reference groups smaller than this are not used
MAX_REF_GROUPS = 12     # the largest reference groups (cost)
EVENT_FLOOR = 0.04      # an arm is changed from this shift of median log expression ...
EVENT_REF_FACTOR = 1.25  # ... or 1.25 x the reference parts' 95th percentile of their largest arm shift, if higher
PART_EVENTS = 3         # a part with >= 3 changed arms (or one at twice the threshold) has a clear signal
CLUSTER_SHARE = 0.5     # a cluster is malignant when parts with a clear signal hold >= half of its tested cells
TUMOUR_SHARE = 0.5      # and most of its cells come from tumour samples
REF_LINEAGE_MIN = 0.5   # reference clusters: their lineage's markers in >= 50% of the cells
REFERENCE_LINEAGES = ("immune", "endothelial", "mural", "fibroblast")
IMMUNE_LINEAGES = ("immune", "T cell", "NK cell", "ILC", "B cell", "plasma cell", "myeloid", "microglia", "mast cell",
                   "neutrophil", "pDC")
WINDOW = 101            # heatmap: genes per window
STEP = 10
CLIP = 3.0
TUMOUR_WORDS = ("cancer", "carcinoma", "adenocarcinoma", "tumor", "tumour", "malignan", "neoplas", "melanoma",
                "glioma", "glioblastoma", "astrocytoma", "sarcoma", "blastoma", "metasta", "mesothelioma", "seminoma",
                "lymphoma", "leukemia", "leukaemia", "myeloma")
NOT_TUMOUR = ("non-tumo", "nontumo", "tumor-free", "tumour-free", "cancer-free", "adjacent normal", "normal adjacent",
              "tumor adjacent", "tumour adjacent", "adjacent non")
DISEASE_COLUMNS = ("disease", "diagnosis", "condition", "status", "sample_type", "tissue_type", "tumor", "tumour",
                   "histology", "pathology", "cancer", "malignan")
MALIGNANT_LABEL = "malignant cell"
MALIGNANT_WORDS = ("malignan", "tumor", "tumour", "cancer", "carcinoma", "neoplas", "metasta")


@lru_cache(maxsize=1)
def positions():
    """Gene positions: DataFrame indexed by upper-case symbol with gene, chrom, start, end."""
    with gzip.open(POSITIONS_FILE, "rt") as fh:
        df = pd.read_csv(fh, sep="\t", comment="#", dtype={"chrom": str})
    df["sym"] = df["gene"].astype(str).str.upper()
    return df.drop_duplicates("sym").set_index("sym")


def is_tumour_text(text):
    """Does a metadata value name a cancer (and not normal tissue next to one)?"""
    low = str(text or "").lower()
    if not low or low in ("nan", "na", "none", "unknown"):
        return False
    if any(w in low for w in NOT_TUMOUR):
        return False
    return any(w in low for w in TUMOUR_WORDS)


def names_malignant(label):
    low = str(label).lower()
    return any(w in low for w in MALIGNANT_WORDS) and "non-" not in low


def tumour_cells(obs):
    """(per-cell bool array or None, the columns that name a cancer): a cell is from tumour tissue when one of its
    disease-like metadata values (columns named like DISEASE_COLUMNS: disease, condition, sample_type, ...) names a
    cancer. None when no such column exists."""
    cols = [c for c in obs.columns if any(k in str(c).lower() for k in DISEASE_COLUMNS)]
    cols = [c for c in cols if obs[c].nunique() <= 500]
    if not cols:
        return None, []
    flag = np.zeros(len(obs), dtype=bool)
    used = []
    for c in cols:
        vals = obs[c].astype(str)
        m = vals.map({v: is_tumour_text(v) for v in vals.unique()}).to_numpy(dtype=bool)
        if m.any():
            used.append(str(c))
        flag |= m
    return flag, used


def arm_of(chrom, start):
    c = str(chrom)
    if c not in CENTROMERE_MB:
        return None
    return f"{c}{'p' if float(start) / 1e6 < CENTROMERE_MB[c] else 'q'}"


def gene_arms(var_names):
    """(column indices into var_names, arm per gene) for the autosomal genes with a position, in genomic order."""
    pos = positions()
    names = pd.Index([str(g).upper() for g in var_names])
    have = np.flatnonzero(names.isin(pos.index))
    p = pos.loc[names[have]]
    keep = p["chrom"].isin(AUTOSOMES).to_numpy()
    have, p = have[keep], p[keep]
    order = np.lexsort((p["start"].to_numpy(), p["chrom"].map({c: i for i, c in enumerate(AUTOSOMES)}).to_numpy()))
    have, p = have[order], p.iloc[order]
    arms = np.array([arm_of(c, s) for c, s in zip(p["chrom"], p["start"])], dtype=object)
    return have, arms


def reference_and_candidates(groups, presence, tumour):
    """Per-cell reference group (str, or None) and the groups that may be called malignant.

    groups: per-cell cluster; presence: scrna_subtypes.lineage_presence per group; tumour: per-cell bool or None."""
    from . import scrna_subtypes as st
    groups = np.asarray(groups).astype(str)
    ref_lin, cand = {}, set()
    for g in pd.unique(groups):
        if g not in presence.index:
            continue
        row = presence.loc[g]
        lb, lv = st.best_lineage(row)
        isref = lb in REFERENCE_LINEAGES and lv >= REF_LINEAGE_MIN
        ref_lin[g] = isref
        # immune: the pan-immune panel or any immune sub-lineage (plasma cells carry little CD45: v1.8 check, heart run
        # as if tumour, a plasma-cell cluster was the one false call)
        imm = max([float(row.get(c, 0.0)) for c in IMMUNE_LINEAGES if c in row.index] or [0.0])
        epi = float(row.get("epithelial", 0.0))
        if not isref and (imm < REF_LINEAGE_MIN or epi > imm):
            cand.add(g)
    tum = np.zeros(len(groups), dtype=bool) if tumour is None else np.asarray(tumour, dtype=bool)
    gtum = pd.Series(tum).groupby(groups).mean().to_dict()
    ref = np.array([g if ref_lin.get(g) else (f"normal:{g}" if (tumour is not None and not tum[i] and gtum[g] < 0.5)
                                               else None) for i, g in enumerate(groups)], dtype=object)
    return ref, cand, gtum


def part_stats(X, var_names, groups, samples, ref_groups):
    """Arm values of every part (cells of one group from one sample, >= PART_MIN cells), against the reference groups
    (module docstring). Returns a dict: parts (DataFrame: group, sample, n, ref_share), arms (parts x arms DataFrame),
    threshold, ref (summary of the reference), n_genes."""
    groups = np.asarray(groups).astype(str)
    samples = np.asarray(samples).astype(str) if samples is not None else np.full(len(groups), "all")
    cols, arms = gene_arms(var_names)
    if len(cols) < 200:
        raise ValueError(f"only {len(cols)} genes have a genomic position (gene symbols are needed)")
    ref = pd.Series(ref_groups, dtype=object)
    rcount = ref.dropna().value_counts()
    rgroups = [r for r in rcount.index if rcount[r] >= REF_GROUP_MIN][:MAX_REF_GROUPS]
    if not rgroups:
        raise ValueError(f"no normal reference group of >= {REF_GROUP_MIN} cells (immune, endothelial, mural or "
                         "fibroblast clusters, or cells from samples the metadata call normal)")
    part = pd.Series([f"{g}\t{s}" for g, s in zip(groups, samples)])
    pc = part.value_counts()
    parts = [p for p in pc.index if pc[p] >= PART_MIN]
    labels = parts + [f"R\t{r}" for r in rgroups]
    li = {x: i for i, x in enumerate(labels)}
    rows = [li[x] for x in part.values if x in li]
    cells = [i for i, x in enumerate(part.values) if x in li]
    rr = [(li[f"R\t{r}"], i) for i, r in enumerate(ref.values) if r is not None and f"R\t{r}" in li]
    rows += [a for a, _ in rr]
    cells += [b for _, b in rr]
    G = sparse.csr_matrix((np.ones(len(rows)), (rows, cells)), shape=(len(labels), len(groups)))
    Xg = X[:, cols]
    Xg = sparse.csr_matrix(Xg)
    n = np.asarray(G.sum(1)).ravel()
    M = np.asarray((G @ Xg).todense()) / n[:, None]
    F = np.asarray((G @ (Xg > 0).astype(np.float32)).todense()) / n[:, None]
    nP = len(parts)
    arm_names = list(dict.fromkeys(arms))
    arm_idx = {a: np.flatnonzero(arms == a) for a in arm_names}
    out = np.zeros((nP, len(arm_names)))
    for i in range(nP):
        V = np.full((len(rgroups), len(arm_names)), np.nan)
        for j in range(len(rgroups)):
            ok = (F[i] >= DET_MIN) & (F[nP + j] >= DET_MIN)
            if ok.sum() < 200:
                continue
            d = M[i] - M[nP + j]
            d = d - np.median(d[ok])
            for k, a in enumerate(arm_names):
                sel = arm_idx[a][ok[arm_idx[a]]]
                if len(sel) >= ARM_MIN_GENES:
                    V[j, k] = np.median(d[sel])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)       # arms without enough genes: all-NaN columns
            lo, hi = np.nanmin(V, 0), np.nanmax(V, 0)
        out[i] = np.nan_to_num(np.where(lo > 0, lo, np.where(hi < 0, hi, 0.0)))
    pdf = pd.DataFrame([p.split("\t") for p in parts], columns=["group", "sample"])
    pdf["n"] = [int(pc[p]) for p in parts]
    refmask = ref.notna().to_numpy()
    pdf["ref_share"] = [float(refmask[(part.values == p)].mean()) for p in parts]
    A = pd.DataFrame(out, columns=arm_names)
    big = np.abs(A.to_numpy()[(pdf["ref_share"] >= 0.9).to_numpy() & (pdf["n"] >= REF_PART_MIN).to_numpy()])
    big = big.max(1) if big.size else np.zeros(0)
    q95 = float(np.quantile(big, 0.95)) if len(big) else 0.0
    thr = max(EVENT_FLOOR, EVENT_REF_FACTOR * q95)
    return {"parts": pdf, "arms": A, "threshold": thr,
            "ref": {"groups": [str(r) for r in rgroups], "n_cells": int(refmask.sum()), "parts_q95": q95,
                    "n_ref_parts": int(len(big))},
            "n_genes": int(len(cols))}


def _arm_text(v, thr, k=4):
    s = v[np.abs(v) >= thr].sort_values(key=np.abs, ascending=False)
    return ", ".join(f"{'+' if x > 0 else '-'}{a}" for a, x in s.head(k).items())


def calls(stats, groups, candidates, gtum, tumour_known=True):
    """Per group: cells, tumour share, cells in tested parts, share of them in parts with a clear signal, the largest
    arm shift and the changed arms of its strongest part, and the call ('malignant', 'no clear copy-number change',
    'reference (normal)', 'not tested: ...'). Returns a DataFrame indexed by group."""
    groups = np.asarray(groups).astype(str)
    thr = stats["threshold"]
    P, A = stats["parts"], stats["arms"]
    sizes = pd.Series(groups).value_counts()
    rows = []
    for g in sorted(sizes.index, key=_natural):
        allp = (P["group"] == g).to_numpy()
        rshare = float((P.loc[allp, "n"] * P.loc[allp, "ref_share"]).sum() / max(1, P.loc[allp, "n"].sum()))
        sel = allp & (P["ref_share"] < 0.9).to_numpy()
        n_test = int(P.loc[sel, "n"].sum())
        pos, best, best_v, arms_txt, n_ev = 0, 0.0, None, "", 0
        for i in np.flatnonzero(sel):
            v = A.iloc[i]
            av = np.abs(v.to_numpy())
            # parts smaller than the reference parts that set the threshold have noisier medians (~1/sqrt(n)): their
            # threshold is scaled up (v1.8 check, skin run as if tumour: a 30-cell part made the one false call)
            t_n = thr * max(1.0, float(np.sqrt(REF_PART_MIN / max(int(P["n"].iloc[i]), 1))))
            ev = int((av >= t_n).sum())
            clear = ev >= PART_EVENTS or av.max() >= 2 * t_n
            pos += int(P["n"].iloc[i]) if clear else 0
            if best_v is None or av.max() > best:
                best, best_v, n_ev = float(av.max()), v, ev
        if best_v is not None:
            arms_txt = _arm_text(best_v, thr)
        share = pos / n_test if n_test else 0.0
        tshare = float(gtum.get(g, 0.0))
        if rshare >= 0.5:
            call = "reference (normal)"
        elif g not in candidates:
            call = "not tested: immune or reference lineage"
        elif n_test < 0.5 * sizes[g]:
            call = f"not tested: fewer than {PART_MIN} cells per sample"
        elif share >= CLUSTER_SHARE and (tshare >= TUMOUR_SHARE or not tumour_known):
            call = "malignant" if tumour_known else "copy-number change (no tumour metadata: not called malignant)"
        elif share >= CLUSTER_SHARE:
            call = "copy-number change, but most cells come from normal samples"
        else:
            call = "no clear copy-number change"
        rows.append({"group": g, "n_cells": int(sizes[g]), "tumour_pct": round(100 * tshare, 1),
                     "tested_cells": n_test, "clear_pct": round(100 * share, 1), "max_arm_shift": round(best, 4),
                     "n_arms_changed": n_ev, "arms": arms_txt, "call": call})
    return pd.DataFrame(rows).set_index("group")


def profile(X, var_names, ref_groups, cells=None, chunk=2000):
    """Per-cell windowed relative expression (the inferCNV heatmap) for the given cells (indices; default all):
    relative to the band of reference group means, clipped at +/-CLIP, averaged over WINDOW genes along each chromosome
    (every STEP genes), centred per cell. Returns (windows DataFrame chrom/start/end/arm, cells x windows array)."""
    cols, arms = gene_arms(var_names)
    pos = positions()
    names = pd.Index([str(g).upper() for g in var_names])
    p = pos.loc[names[cols]]
    chrom = p["chrom"].to_numpy()
    ref = pd.Series(ref_groups, dtype=object)
    Xg = sparse.csr_matrix(X[:, cols])
    means = []
    for r, idx in ref.dropna().groupby(ref.dropna()).groups.items():
        idx = np.asarray(list(idx))
        if len(idx) >= REF_GROUP_MIN:
            means.append(np.asarray(Xg[idx].mean(0)).ravel())
    if not means:
        raise ValueError("no reference group")
    lo, hi = np.min(means, axis=0), np.max(means, axis=0)
    win = []
    bounds = np.flatnonzero(np.r_[True, chrom[1:] != chrom[:-1], True])
    for a, b in zip(bounds[:-1], bounds[1:]):
        w = min(WINDOW, b - a)
        if b - a < 25:
            continue
        for s in range(a, b - w + 1, STEP):
            win.append((s, s + w))
    starts = np.array([w[0] for w in win])
    stops = np.array([w[1] for w in win])
    idx = np.arange(X.shape[0]) if cells is None else np.asarray(cells)
    out = np.empty((len(idx), len(win)), dtype=np.float32)
    for a in range(0, len(idx), chunk):
        D = Xg[idx[a:a + chunk]].toarray()
        rel = np.where(D > hi, D - hi, np.where(D < lo, D - lo, 0.0))
        np.clip(rel, -CLIP, CLIP, out=rel)
        cs = np.concatenate([np.zeros((rel.shape[0], 1)), np.cumsum(rel, axis=1)], axis=1)
        sm = (cs[:, stops] - cs[:, starts]) / (stops - starts)
        sm -= np.median(sm, axis=1, keepdims=True)
        out[a:a + chunk] = sm
    wdf = pd.DataFrame({"chrom": chrom[starts], "start": p["start"].to_numpy()[starts],
                        "end": p["end"].to_numpy()[stops - 1], "arm": arms[starts]})
    return wdf, out


def _natural(s):
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", str(s)) if t]
