"""qPCR computations that do not depend on the session: melt-curve peaks, reference-gene stability (geNorm,
NormFinder), and absolute quantification limits from a dilution series.

Melt curves
    melt_derivative(temp, fluor=None, deriv=None) -> (grid, -dF/dT)
        Raw fluorescence is sorted by temperature, averaged where readings repeat, put on a 0.1 degC grid,
        smoothed (Savitzky-Golay, about 1 degC window) and differentiated. An instrument's derivative is
        resampled and smoothed the same way.
    melt_peaks(grid, d, min_rel=0.1) -> [{"tm", "height"}], highest first
        Peaks with a height of at least min_rel of the highest one and a prominence of at least half that;
        Tm by parabolic interpolation around the maximum.

Reference genes (both work on log2 relative quantities, L = -log2(E) * Ct, samples x genes)
    genorm(L) -> Vandesompele et al. 2002 (Genome Biol 3:research0034): pairwise variation V_jk = SD of
        log2(a_j / a_k) over samples; gene stability M_j = mean_k V_jk; the least stable gene is removed
        step by step; pairwise variation V_n/n+1 = SD of log2(NF_n / NF_n+1) with NF_n the geometric mean
        of the n most stable genes. The recommended number of reference genes is the smallest n with
        V_n/n+1 < 0.15.
    normfinder(L, groups) -> Andersen et al. 2004 (Cancer Res 64:5245), the model-based stability value
        (intra- and intergroup variation combined, as in the authors' R code and NormqPCR's
        stabMeasureRho); with no groups, the intragroup SD only. Also the best pair of genes.
"""

import itertools
import math

import numpy as np

GENORM_V_CUTOFF = 0.15
GENORM_M_HOMOGENEOUS = 0.5     # Hellemans et al. 2007: M below 0.5 in homogeneous samples, 1.0 in heterogeneous
GENORM_M_HETEROGENEOUS = 1.0


# ------------------------------------------------------------------ melt curves
def melt_derivative(temp, fluor=None, deriv=None, step=0.1, window_c=1.0):
    from scipy.signal import savgol_filter
    t = np.asarray(temp, float)
    y = np.asarray(deriv if deriv is not None else fluor, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    if len(t) < 7:
        return None, None
    order = np.argsort(t, kind="stable")
    t, y = t[order], y[order]
    # readings at (nearly) the same temperature: average them
    ut, inv = np.unique(np.round(t, 2), return_inverse=True)
    uy = np.bincount(inv, weights=y) / np.bincount(inv)
    if len(ut) < 7 or ut[-1] - ut[0] < 2:
        return None, None
    grid = np.arange(ut[0], ut[-1] + step / 2, step)
    yi = np.interp(grid, ut, uy)
    w = max(5, int(round(window_c / step)) | 1)
    if w >= len(grid):
        w = len(grid) - 1 if (len(grid) - 1) % 2 else len(grid) - 2
    if w < 5:
        return None, None
    if deriv is not None:
        d = savgol_filter(yi, w, 2)
    else:
        d = -savgol_filter(yi, w, 2, deriv=1, delta=step)
    return grid, d


def melt_peaks(grid, d, min_rel=0.1, min_tm=None):
    from scipy.signal import find_peaks
    if grid is None or len(grid) < 5:
        return []
    d = np.asarray(d, float)
    base = float(np.percentile(d, 5))
    y = d - base
    top = float(y.max())
    if top <= 0:
        return []
    idx, props = find_peaks(y, height=min_rel * top, prominence=0.5 * min_rel * top)
    out = []
    for i in idx:
        tm = float(grid[i])
        if 0 < i < len(y) - 1:
            a, b, c = y[i - 1], y[i], y[i + 1]
            den = a - 2 * b + c
            if den != 0:
                tm += 0.5 * (a - c) / den * (grid[1] - grid[0])
        if min_tm is not None and tm < min_tm:
            continue
        out.append({"tm": tm, "height": float(y[i])})
    return sorted(out, key=lambda p: -p["height"])


# ------------------------------------------------------------------ geNorm
def _pairwise_v(L):
    k = L.shape[1]
    V = np.zeros((k, k))
    for j, m in itertools.combinations(range(k), 2):
        V[j, m] = V[m, j] = float(np.std(L[:, j] - L[:, m], ddof=1))
    return V


def genorm_m(L):
    """M per gene (columns of L) with all of them as candidates."""
    k = L.shape[1]
    V = _pairwise_v(L)
    return V.sum(axis=1) / (k - 1)


def genorm(L, genes, cutoff=GENORM_V_CUTOFF, min_n=2):
    """L: samples x genes, log2 relative quantities (rows with any NaN must be removed first). min_n: the
    smallest number of genes considered (2 as in qbase+; Vandesompele et al. 2002 started at 3)."""
    L = np.asarray(L, float)
    genes = list(genes)
    if L.shape[1] < 2 or L.shape[0] < 2:
        raise ValueError("geNorm needs at least two genes and two samples")
    m_all = dict(zip(genes, genorm_m(L)))
    keep = list(range(len(genes)))
    steps, removed = [], []
    while len(keep) >= 2:
        M = genorm_m(L[:, keep])
        steps.append({"genes": [genes[i] for i in keep], "M": {genes[i]: float(v) for i, v in zip(keep, M)},
                      "mean_M": float(np.mean(M))})
        if len(keep) == 2:
            break
        worst = keep[int(np.argmax(M))]
        removed.append(genes[worst])
        keep.remove(worst)
    best_two = steps[-1]["genes"]
    ranking = list(best_two) + removed[::-1]        # most stable first (the best two cannot be ordered)
    # pairwise variation V_n/n+1 from n = 2
    pos = {g: i for i, g in enumerate(genes)}
    V = {}
    for n in range(2, len(genes)):
        a = L[:, [pos[g] for g in ranking[:n]]].mean(axis=1)        # log2 NF_n (geometric mean)
        b = L[:, [pos[g] for g in ranking[:n + 1]]].mean(axis=1)
        V[n] = float(np.std(a - b, ddof=1))
    rec = next((n for n in sorted(V) if n >= min_n and V[n] < cutoff), None)
    return {"M": {g: float(v) for g, v in m_all.items()}, "steps": steps, "ranking": ranking,
            "M_at_removal": {s["genes"][int(np.argmax([s["M"][g] for g in s["genes"]]))]:
                             max(s["M"].values()) for s in steps[:-1]} | {g: steps[-1]["M"][g] for g in best_two},
            "V": V, "recommended_n": rec, "cutoff": cutoff}


# ------------------------------------------------------------------ NormFinder
def normfinder(L, genes, groups=None):
    """L: samples x genes (log2). groups: one label per sample, or None. Returns stability per gene (lower is
    more stable), the intra-/intergroup components and the best pair."""
    X = np.asarray(L, float)
    genes = list(genes)
    n, k = X.shape
    if k < 3:
        raise ValueError("NormFinder needs at least three genes")
    if groups is None or len(set(groups)) < 2:
        mei = X.mean(axis=0)
        mej = X.mean(axis=1)
        me = X.mean()
        r = X - mej[:, None] - mei[None, :] + me
        a = (r ** 2).sum(axis=0) / (n - 1)
        var = (a - a.sum() / (k * (k - 1))) / (1 - 2 / k)
        var = np.maximum(var, 0)
        rho = np.sqrt(var)
        return {"stability": dict(zip(genes, map(float, rho))), "grouped": False,
                "intragroup_var": dict(zip(genes, map(float, var))), "best_gene": genes[int(np.argmin(rho))],
                **_best_pair(genes, np.zeros((1, k)), var[None, :], grouped=False)}
    groups = np.asarray([str(g) for g in groups])
    levels = sorted(set(groups))
    m = len(levels)
    ngr = np.array([int((groups == g).sum()) for g in levels])
    if (ngr < 2).any():
        raise ValueError("every NormFinder group needs at least two samples")
    mej = X.mean(axis=1)
    meigr = np.vstack([X[groups == g].mean(axis=0) for g in levels])        # m x k
    megr = meigr.mean(axis=1)
    var_g = np.zeros((m, k))
    for i, g in enumerate(levels):
        xt = X[groups == g]
        r = xt - meigr[i][None, :] - mej[groups == g][:, None] + megr[i]
        a = (r ** 2).sum(axis=0) / (ngr[i] - 1)
        var_g[i] = (a - a.sum() / (k * (k - 1))) / (1 - 2 / k)
    var_g = np.maximum(var_g, 0)
    m1i = meigr.mean(axis=0)
    m1j = meigr.mean(axis=1)
    m1 = m1j.mean()
    dif = meigr - m1j[:, None] - m1i[None, :] + m1                          # m x k intergroup differences
    va = var_g / ngr[:, None]
    tau = max(float((dif ** 2).sum() / ((m - 1) * (k - 1)) - va.mean()), 0.0)
    dnew = dif * tau / (tau + va) if tau > 0 else np.zeros_like(dif)
    vanew = va + (tau * va / (tau + va) if tau > 0 else 0)
    rho = (np.abs(dnew) + np.sqrt(vanew)).mean(axis=0)
    return {"stability": dict(zip(genes, map(float, rho))), "grouped": True, "groups": levels,
            "intragroup_var": {g: dict(zip(genes, map(float, var_g[i]))) for i, g in enumerate(levels)},
            "intergroup_diff": {g: dict(zip(genes, map(float, dif[i]))) for i, g in enumerate(levels)},
            "best_gene": genes[int(np.argmin(rho))], **_best_pair(genes, dnew, vanew, grouped=True)}


def _best_pair(genes, d, v, grouped):
    """The pair of genes whose average is most stable: |(d1 + d2) / 2| + sqrt((v1 + v2) / 4), mean over groups."""
    best, bv = None, math.inf
    for i, j in itertools.combinations(range(len(genes)), 2):
        if grouped:
            val = float((np.abs((d[:, i] + d[:, j]) / 2) + np.sqrt((v[:, i] + v[:, j]) / 4)).mean())
        else:
            val = float(np.sqrt((v[0, i] + v[0, j]) / 4))
        if val < bv:
            best, bv = (genes[i], genes[j]), val
    return {"best_pair": list(best) if best else None, "best_pair_stability": bv if best else None}


# ------------------------------------------------------------------ dilution series limits
def dilution_limits(points, curve, loq_cv_pct=35.0, lod_rate=0.95):
    """points: [{"quantity", "n", "n_detected", "cts"}] of one target's dilution series; curve: fitted standard
    curve. LOD: the lowest quantity at which at least lod_rate of replicates amplified (and every higher one).
    LOQ: the lowest quantity at or above the LOD whose back-calculated quantities have a CV <= loq_cv_pct (and
    every higher one). Dynamic range: LOQ to the highest standard, in log10 units."""
    pts = sorted(points, key=lambda p: -p["quantity"])
    s, b = curve["slope"], curve["intercept"]
    lod, loq = None, None
    rows = []
    for p in pts:
        rate = p["n_detected"] / p["n"] if p["n"] else 0.0
        cts = np.asarray(p["cts"], float)
        cts = cts[np.isfinite(cts)]
        q = 10 ** ((cts - b) / s) if len(cts) else np.array([])
        cv = float(np.std(q, ddof=1) / np.mean(q) * 100) if len(q) > 1 else float("nan")
        rows.append({"quantity": p["quantity"], "n": p["n"], "n_detected": p["n_detected"], "detection_rate": rate,
                     "back_calculated_mean": float(np.mean(q)) if len(q) else float("nan"), "cv_pct": cv})
    ok_lod = True
    for r in rows:                       # highest quantity first; stop at the first failure
        ok_lod = ok_lod and r["detection_rate"] >= lod_rate
        if ok_lod:
            lod = r["quantity"]
    ok_loq = True
    for r in rows:
        if lod is None or r["quantity"] < lod:
            break
        ok_loq = ok_loq and np.isfinite(r["cv_pct"]) and r["cv_pct"] <= loq_cv_pct
        if ok_loq:
            loq = r["quantity"]
    top = rows[0]["quantity"] if rows else None
    return {"points": rows, "lod": lod, "loq": loq, "highest": top,
            "dynamic_range_log10": (math.log10(top / loq) if loq and top else None),
            "loq_cv_pct": loq_cv_pct, "lod_rate": lod_rate}
