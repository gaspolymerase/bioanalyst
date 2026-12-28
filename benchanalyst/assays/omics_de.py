"""Differential analysis shared by bulk RNA-seq, proteomics and scRNA pseudobulk.

Two-group pseudobulk test (scRNA)
---------------------------------
`de_test(C, is_b, method)`, `_nb_glm`, `fit_f_dist`, `bh`, `size_factors` and `_trigamma_inverse` were moved here
from scrna.py unchanged; scrna.py imports them back, so its numbers are identical (tests/test_omics_de.py checks the
general model below against `de_test` too).

General linear models (bulk RNA-seq, proteomics)
------------------------------------------------
limma's approach (Smyth 2004; Law et al. 2014; Ritchie et al. 2015), written for numpy:

    design = build_design(info, factor, levels=None, covariates=(), block=None)
    fit = lm_fit(Y, design.X, weights=None)       # features x samples; NaN = missing (per-feature residual df)
    eb = ebayes(fit, trend=False)                 # empirical-Bayes variance moderation (limma eBayes / squeezeVar)
    res = contrast_table(fit, eb, c)              # log2 FC, SE, 95% CI, moderated t, p, BH FDR
    voom(counts, X, lib_size)                     # log-CPM and precision weights from the mean-variance trend
    tmm_factors(C), filter_by_expr(C, group=...)  # edgeR's TMM and filterByExpr rules
    nb_glm(C, X, offset, contrasts)               # NB GLM: DESeq2-style dispersions, Wald tests, Cook's distances

Design: the main factor is coded as cell means (one column per level, `~ 0 + group`), covariates and the blocking
factor (pairs, subjects) as treatment-coded fixed effects; a numeric covariate is centred. A contrast is a vector over
the columns ("B - A"). A design whose columns are linearly dependent (batch confounded with condition) is not
estimable and is refused; a nearly confounded one is reported with the factor by which the covariate inflates the
contrast's standard error.

Contrast standard errors follow limma's contrasts.fit: per feature, the unscaled standard deviations of the
coefficients combined through the correlation of the unweighted design (exact without weights or missing values; the
same approximation limma makes with voom weights or NAs). `exact=True` uses each feature's own (X'WX)^-1 instead.
"""

import math
import re
import warnings
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import special, stats


class OmicsError(ValueError):
    pass


@contextmanager
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with np.errstate(all="ignore"):
            yield


# ====================================================================== moved from scrna.py (unchanged)
def _trigamma_inverse(x):
    """Solve trigamma(y) = x (limma's Newton iteration)."""
    if x > 1e7:
        return 1 / math.sqrt(x)
    if x < 1e-6:
        return 1 / x
    y = 0.5 + 1 / x
    for _ in range(50):
        tri = special.polygamma(1, y)
        dif = tri * (1 - tri / x) / special.polygamma(2, y)
        y += dif
        if -dif / y < 1e-8:
            break
    return float(y)


def fit_f_dist(s2, df, covariate=None):
    """Empirical-Bayes prior (d0, s0^2) for gene variances (Smyth 2004, limma fitFDist);
    with a covariate (mean expression), s0^2 follows a quadratic trend (limma-trend)."""
    s2 = np.maximum(s2, 1e-8)
    z = np.log(s2)
    e = z - special.digamma(df / 2) + math.log(df / 2)
    if covariate is not None and len(e) >= 10:
        coef = np.polyfit(covariate, e, 2)
        emean = np.polyval(coef, covariate)
        resid = e - emean
        evar = float(np.sum(resid ** 2) / (len(e) - 3)) - float(special.polygamma(1, df / 2))
    else:
        emean = np.full_like(e, e.mean())
        evar = float(np.var(e, ddof=1)) - float(special.polygamma(1, df / 2))
    if evar > 0:
        d0 = 2 * _trigamma_inverse(evar)
        s0 = np.exp(emean + special.digamma(d0 / 2) - math.log(d0 / 2))
    else:
        d0, s0 = np.inf, np.exp(emean)
    return d0, s0


def bh(p):
    p = np.asarray(p, float)
    out = np.full_like(p, np.nan)
    ok = np.isfinite(p)
    if ok.any():
        out[ok] = stats.false_discovery_control(p[ok])
    return out


def size_factors(C):
    """DESeq median-of-ratios size factors for a genes x samples count matrix."""
    pos = (C > 0).all(1)
    if pos.sum() >= 10:
        lg = np.log(C[pos])
        sf = np.exp(np.median(lg - lg.mean(1, keepdims=True), axis=0))
    else:
        lib = C.sum(0)
        sf = lib / np.exp(np.mean(np.log(lib)))
    return sf


DE_METHODS = ("moderated_t", "nb_glm", "welch")


def de_test(C, is_b, method="moderated_t"):
    """Test genes x samples pseudobulk counts C between groups (is_b True = group b).
    Returns a DataFrame with log2fc (b over a), ave_logcpm, stat, p, fdr."""
    C = np.asarray(C, float)
    is_b = np.asarray(is_b, bool)
    na, nb = int((~is_b).sum()), int(is_b.sum())
    lib = C.sum(0)
    eff = size_factors(C) * np.exp(np.mean(np.log(lib)))
    logcpm = np.log2((C + 0.5) / (eff + 1.0) * 1e6)
    ma, mb = logcpm[:, ~is_b].mean(1), logcpm[:, is_b].mean(1)
    ave = logcpm.mean(1)
    lfc = mb - ma
    if method == "moderated_t":
        df = na + nb - 2
        ss = ((logcpm[:, ~is_b] - ma[:, None]) ** 2).sum(1) + ((logcpm[:, is_b] - mb[:, None]) ** 2).sum(1)
        s2 = ss / df
        d0, s0 = fit_f_dist(s2, df, ave)
        if np.isinf(d0):
            s2p, dft = s0, np.inf
        else:
            s2p = (d0 * s0 + df * s2) / (d0 + df)
            dft = df + d0
        t = lfc / np.sqrt(s2p * (1 / na + 1 / nb))
        p = 2 * (stats.norm.sf(np.abs(t)) if np.isinf(dft) else stats.t.sf(np.abs(t), dft))
        stat, extra = t, {"prior_df": float(d0) if np.isfinite(d0) else None}
    elif method == "welch":
        with _quiet():
            r = stats.ttest_ind(logcpm[:, is_b], logcpm[:, ~is_b], axis=1, equal_var=False)
        stat, p, extra = r.statistic, r.pvalue, {}
    elif method == "nb_glm":
        stat, p, lfc, extra = _nb_glm(C, is_b, eff)
    else:
        raise OmicsError(f"unknown DE method {method!r}; use one of {DE_METHODS}")
    df_ = pd.DataFrame({"log2fc": lfc, "ave_logcpm": ave, "logcpm_a": ma, "logcpm_b": mb,
                        "stat": stat, "p": p})
    df_["fdr"] = bh(df_["p"].values)
    return df_, extra


def _nb_glm(C, is_b, eff):
    import statsmodels.api as sm
    norm = C / (eff / eff.mean())
    alpha = []
    for grp in (~is_b, is_b):
        m, v = norm[:, grp].mean(1), norm[:, grp].var(1, ddof=1)
        alpha.append((v - m) / np.maximum(m, 1e-8) ** 2)
    a_gene = np.clip(np.nanmean(np.vstack(alpha), 0), 1e-4, 10)
    a_common = float(np.median(a_gene))
    # shrink gene-wise dispersion toward the median, but never below it: with 2-4 samples
    # per group a gene-wise estimate below the common one is mostly noise (DESeq2 keeps
    # the larger of fitted and gene-wise for the same reason)
    a_post = np.maximum(np.sqrt(a_gene * a_common), a_common)
    X = sm.add_constant(is_b.astype(float))
    off = np.log(eff)
    stat, p, lfc = (np.full(len(C), np.nan) for _ in range(3))
    with _quiet():
        for i in range(len(C)):
            try:
                fit = sm.GLM(C[i], X, family=sm.families.NegativeBinomial(alpha=a_post[i]), offset=off).fit()
                lfc[i] = fit.params[1] / math.log(2)
                stat[i] = fit.tvalues[1]
                p[i] = fit.pvalues[1]
            except Exception:
                continue
    return stat, p, lfc, {"common_dispersion": a_common}


# ====================================================================== design
MIN_REPLICATES = 3            # the group rule of stats.py: fewer than 3 replicates in a group, no test
CONTROL = re.compile(r"^(wt|wild[ _-]?type|controls?|ctrl|ctl|vehicle|veh|untreated|mock|naive|sham|baseline|pbs|dmso|"
                     r"saline|scrambled?|non[ _-]?targeting|nt|placebo|unstimulated|day[ _-]?0|t0|normal|healthy)$", re.I)
NEAR_CONFOUNDED_VIF = 1.8     # covariates that inflate a contrast's variance >= 1.8x (SE >= 1.34x): "nearly confounded"


@dataclass
class Design:
    X: np.ndarray                         # samples x columns
    columns: list
    samples: list
    factor: str
    levels: list                          # main-factor levels, reference first
    groups: dict                          # sample -> level
    covariates: list = field(default_factory=list)
    block: str | None = None
    rank: int = 0
    estimable: bool = True
    problems: list = field(default_factory=list)   # [{"kind", "message", ...}]

    @property
    def df_residual(self):
        return len(self.samples) - self.rank

    def level_col(self, level):
        return self.columns.index(f"{self.factor}:{level}")

    def contrast(self, b, a):
        """The contrast vector for level b minus level a."""
        c = np.zeros(len(self.columns))
        for lv, w in ((b, 1.0), (a, -1.0)):
            if lv not in self.levels:
                raise OmicsError(f"no group {lv!r}; groups are {self.levels}")
            c[self.level_col(lv)] += w
        return c

    def describe(self):
        cov = ", ".join(self.covariates + ([self.block] if self.block else []))
        return (f"~ 0 + {self.factor}" + (f" + {cov}" if cov else "") + f" ({len(self.samples)} samples, "
                f"{len(self.columns)} coefficients, {self.df_residual} residual df)")

    def to_dict(self):
        return {"factor": self.factor, "levels": self.levels, "covariates": self.covariates, "block": self.block,
                "columns": self.columns, "samples": self.samples, "rank": self.rank, "estimable": self.estimable,
                "formula": self.describe(), "problems": self.problems}


def _numeric(v):
    try:
        x = pd.to_numeric(pd.Series(v), errors="raise")
        return x.astype(float).to_numpy()
    except (ValueError, TypeError):
        return None


def build_design(info, factor, levels=None, covariates=(), block=None):
    """The design matrix from a sample table (DataFrame indexed by sample, one column per field). Samples without a
    value for the factor are dropped; covariates with one value are dropped with a note. Raises OmicsError when the
    factor has fewer than two levels. A rank-deficient design comes back with estimable=False and the reason."""
    info = info.copy()
    info.index = info.index.astype(str)
    if factor not in info.columns:
        raise OmicsError(f"no field {factor!r} in the sample information; fields are {list(info.columns)}")
    keep = info[factor].notna() & (info[factor].astype(str).str.strip() != "")
    info = info[keep]
    grp = info[factor].astype(str)
    found = list(dict.fromkeys(grp))
    if levels:
        levels = [str(x) for x in levels]
        missing = [lv for lv in levels if lv not in found]
        if missing:
            raise OmicsError(f"group(s) {missing} not found in {factor!r}; groups are {found}")
        levels = levels + [lv for lv in sorted(found) if lv not in levels]
    else:                                  # a control-like group is the reference, then the rest by name
        levels = sorted(found, key=lambda g: (not CONTROL.match(g.strip()), g))
    if len(levels) < 2:
        raise OmicsError(f"{factor!r} has one group ({levels}); a comparison needs two")
    samples = list(info.index)
    cols, X = [], []
    for lv in levels:
        cols.append(f"{factor}:{lv}")
        X.append((grp == lv).astype(float).to_numpy())
    problems, used_cov = [], []
    for cv in list(covariates or ()) + ([block] if block else []):
        if cv not in info.columns:
            raise OmicsError(f"no field {cv!r} in the sample information; fields are {list(info.columns)}")
        vals = info[cv]
        if vals.isna().any() or (vals.astype(str).str.strip() == "").any():
            raise OmicsError(f"{cv!r} is missing for {list(vals.index[vals.isna() | (vals.astype(str).str.strip() == '')])}")
        num = _numeric(vals) if cv != block else None
        if num is not None and len(np.unique(num)) > 2 and cv != block:
            cols.append(cv)
            X.append(num - num.mean())
        else:
            lv_c = sorted(vals.astype(str).unique())
            if len(lv_c) < 2:
                problems.append({"kind": "constant_covariate", "field": cv,
                                 "message": f"{cv} has one value ({lv_c[0]}) and was left out of the design"})
                continue
            for lv in lv_c[1:]:
                cols.append(f"{cv}:{lv}")
                X.append((vals.astype(str) == lv).astype(float).to_numpy())
        used_cov.append(cv)
    X = np.column_stack(X)
    rank = int(np.linalg.matrix_rank(X))
    d = Design(X, cols, samples, factor, levels, dict(zip(samples, grp)),
               [c for c in used_cov if c != block], block if block in used_cov else None, rank, rank == X.shape[1],
               problems)
    if not d.estimable:
        d.problems.append({"kind": "not_estimable", "message": _rank_message(d, info)})
    elif d.df_residual < 1:
        d.estimable = False
        d.problems.append({"kind": "no_residual_df",
                           "message": f"the design has as many coefficients ({len(cols)}) as samples ({len(samples)}): "
                                      "no residual degrees of freedom, so no variance and no test"})
    return d


def _rank_message(d, info):
    """Which covariate makes the design rank-deficient: the first whose removal restores full rank."""
    for cv in d.covariates + ([d.block] if d.block else []):
        keep = [i for i, c in enumerate(d.columns) if not (c == cv or c.startswith(cv + ":"))]
        if np.linalg.matrix_rank(d.X[:, keep]) == len(keep):
            tab = pd.crosstab(info.loc[d.samples, cv].astype(str), info.loc[d.samples, d.factor].astype(str))
            return (f"{cv} is confounded with {d.factor}: the effect of {d.factor} cannot be separated from {cv} "
                    f"(samples per {cv} x {d.factor}: {tab.to_dict()}); the design is not estimable")
    return f"the design matrix is rank-deficient (rank {d.rank} < {len(d.columns)} columns); it is not estimable"


def variance_inflation(d, c):
    """How much the covariates/block inflate the variance of contrast c: c'(X'X)^-1 c with them over without them."""
    full = float(c @ np.linalg.pinv(d.X.T @ d.X) @ c)
    k = len(d.levels)
    base = float(c[:k] @ np.linalg.pinv(d.X[:, :k].T @ d.X[:, :k]) @ c[:k])
    return full / base if base > 0 else np.inf


def parse_contrasts(spec, levels):
    """Contrasts from 'B-A', 'B vs A', ['B', 'A'], {'b': 'B', 'a': 'A'} or a list of these. None: every level against
    the reference (the first level). 'all_pairs': every pair. Returns [(b, a)]."""
    levels = [str(x) for x in levels]
    if spec is None or spec == "" or spec == []:
        return [(lv, levels[0]) for lv in levels[1:]]
    if isinstance(spec, str) and spec.strip().lower() in ("all_pairs", "pairwise", "all"):
        return [(levels[j], levels[i]) for i in range(len(levels)) for j in range(i + 1, len(levels))]
    if isinstance(spec, (str, dict)):
        items = [spec]
    elif isinstance(spec, (list, tuple)) and len(spec) == 2 and all(isinstance(x, str) and x in levels for x in spec):
        items = [list(spec)]
    else:
        items = list(spec)
    out = []
    for it in items:
        if isinstance(it, dict):
            b = it.get("b") or it.get("treatment") or it.get("test")
            a = it.get("a") or it.get("reference") or it.get("control")
        elif isinstance(it, (list, tuple)) and len(it) == 2:
            b, a = it
        elif isinstance(it, str):
            b = a = None
            m = re.split(r"\s+(?:vs\.?|versus|over)\s+", it.strip(), maxsplit=1, flags=re.I)
            if len(m) == 2:
                b, a = m
            else:                      # 'B - A': split at the dash whose two sides are group names
                for k in [i for i, ch in enumerate(it) if ch == "-"]:
                    if it[:k].strip() in levels and it[k + 1:].strip() in levels:
                        b, a = it[:k], it[k + 1:]
                        break
            if b is None:
                raise OmicsError(f"cannot read the contrast {it!r}; write 'B - A' or 'B vs A' with groups {levels}")
        else:
            raise OmicsError(f"cannot read the contrast {it!r}")
        b, a = str(b).strip(), str(a).strip()
        for lv in (b, a):
            if lv not in levels:
                raise OmicsError(f"contrast {b} vs {a}: no group {lv!r}; groups are {levels}")
        if a == b:
            raise OmicsError(f"contrast {b} vs {a} compares a group with itself")
        if (b, a) not in out:
            out.append((b, a))
    return out


# ====================================================================== linear models
def _ns_basis(x, df):
    """A natural cubic spline basis with `df` columns including the intercept (the column space of R's
    splines::ns(x, df, intercept=TRUE); boundary knots at the range, interior knots at quantiles)."""
    x = np.asarray(x, float)
    if df <= 1:
        return np.ones((len(x), 1))
    if df == 2:
        return np.column_stack([np.ones(len(x)), x])
    inner = np.quantile(x, np.linspace(0, 1, df)[1:-1])
    knots = np.concatenate([[x.min()], inner, [x.max()]])
    K = len(knots)

    def d(k):
        return (np.maximum(x - knots[k], 0) ** 3 - np.maximum(x - knots[K - 1], 0) ** 3) / (knots[K - 1] - knots[k])
    cols = [np.ones(len(x)), x] + [d(k) - d(K - 2) for k in range(K - 2)]
    return np.column_stack(cols)


def fit_f_dist_general(s2, df, covariate=None):
    """limma fitFDist for residual variances with per-feature df (features with missing values have fewer); with a
    covariate (average expression) the prior variance follows a natural-spline trend in it, as limma-trend does
    (spline df 1 + [n>=3] + [n>=6] + [n>=30]). Returns (d0, s0^2 per feature)."""
    s2 = np.asarray(s2, float)
    df = np.broadcast_to(np.asarray(df, float), s2.shape).astype(float)
    m = float(np.median(s2)) if len(s2) else 1.0
    s2 = np.maximum(s2, 1e-5 * (m if m > 0 else 1.0))
    e = np.log(s2) - special.digamma(df / 2) + np.log(df / 2)
    n = len(e)
    if covariate is not None and n >= 3:
        k = 1 + (n >= 3) + (n >= 6) + (n >= 30)
        B = _ns_basis(np.asarray(covariate, float), k)
        coef, *_ = np.linalg.lstsq(B, e, rcond=None)
        emean = B @ coef
        k = np.linalg.matrix_rank(B)
    else:
        emean = np.full_like(e, e.mean())
        k = 1
    evar = float(np.sum((e - emean) ** 2) / max(n - k, 1)) - float(np.mean(special.polygamma(1, df / 2)))
    if evar > 0:
        d0 = 2 * _trigamma_inverse(evar)
        s0 = np.exp(emean + special.digamma(d0 / 2) - math.log(d0 / 2))
    else:
        d0, s0 = np.inf, np.exp(emean)
    return d0, s0, (B, coef) if covariate is not None and n >= 3 else None


@dataclass
class LmFit:
    coef: np.ndarray              # features x columns (NaN: not estimable for that feature)
    stdev_unscaled: np.ndarray    # features x columns
    sigma: np.ndarray             # residual SD per feature (NaN when df = 0)
    df_residual: np.ndarray       # per feature
    cov_coefficients: np.ndarray  # columns x columns, from the unweighted design (limma's cov.coefficients)
    cov_gene: np.ndarray | None   # features x columns x columns: each feature's own (X'WX)^-1
    amean: np.ndarray             # average of each feature's observed values
    n_obs: np.ndarray
    X: np.ndarray


def lm_fit(Y, X, weights=None):
    """Least squares per feature (weighted when weights are given; NaN values are left out of that feature's fit, so
    its residual df is its number of observations minus its rank). limma's lmFit."""
    Y = np.asarray(Y, float)
    X = np.asarray(X, float)
    G, n = Y.shape
    p = X.shape[1]
    obs = np.isfinite(Y)
    with _quiet():
        amean = np.nanmean(np.where(obs, Y, np.nan), axis=1) if n else np.full(G, np.nan)
    cov_coef = np.linalg.pinv(X.T @ X)
    if weights is None and obs.all():
        coef = Y @ X @ cov_coef.T
        resid = Y - coef @ X.T
        rank = int(np.linalg.matrix_rank(X))
        df = np.full(G, float(n - rank))
        with _quiet():
            sigma = np.sqrt((resid ** 2).sum(1) / df) if n > rank else np.full(G, np.nan)
        su = np.tile(np.sqrt(np.diag(cov_coef)), (G, 1))
        return LmFit(coef, su, sigma, df, cov_coef, np.broadcast_to(cov_coef, (G, p, p)), amean,
                     obs.sum(1).astype(float), X)
    W = np.ones_like(Y) if weights is None else np.asarray(weights, float)
    W = np.where(obs, W, 0.0)
    sw = np.sqrt(W)
    Xw = sw[:, :, None] * X[None, :, :]
    yw = sw * np.where(obs, Y, 0.0)
    pinv = np.linalg.pinv(Xw, rcond=1e-10)                 # G x p x n
    coef = np.einsum("gpn,gn->gp", pinv, yw)
    cov = pinv @ np.swapaxes(pinv, 1, 2)                     # (X'WX)^+
    P = pinv @ Xw                                            # projection onto the row space, G x p x p
    eye = np.eye(p)
    estimable = np.linalg.norm(P - eye[None], axis=2) < 1e-6  # G x p
    rank = np.rint(np.trace(P, axis1=1, axis2=2)).astype(int)
    resid = yw - np.einsum("gnp,gp->gn", Xw, coef)
    nobs = obs.sum(1)
    df = (nobs - rank).astype(float)
    with _quiet():
        sigma = np.where(df > 0, np.sqrt((resid ** 2).sum(1) / np.where(df > 0, df, 1)), np.nan)
    su = np.sqrt(np.maximum(np.diagonal(cov, axis1=1, axis2=2), 0))
    coef = np.where(estimable, coef, np.nan)
    su = np.where(estimable, su, np.nan)
    return LmFit(coef, su, sigma, df, cov_coef, cov, amean, nobs.astype(float), X)


@dataclass
class EBayes:
    s2_prior: np.ndarray
    df_prior: float
    s2_post: np.ndarray
    df_total: np.ndarray
    trend: bool


def ebayes(fit, trend=False, covariate=None):
    """Empirical-Bayes moderation of the residual variances (limma eBayes / squeezeVar, robust=FALSE): a scaled
    inverse-chi-square prior fitted to all features (its scale following a trend in the average expression when
    trend=True), and each feature's posterior variance with df_residual + df_prior degrees of freedom (capped at the
    pooled residual df)."""
    s2 = fit.sigma ** 2
    df = fit.df_residual
    ok = np.isfinite(s2) & (df > 0)
    if ok.sum() < 3:
        raise OmicsError("fewer than 3 features with residual degrees of freedom: no variance to moderate")
    cov = (fit.amean if covariate is None else np.asarray(covariate, float)) if trend else None
    d0, s0_ok, spl = fit_f_dist_general(s2[ok], df[ok], cov[ok] if trend else None)
    s0 = np.full(len(s2), np.nan)
    s0[ok] = s0_ok
    if (~ok).any():                    # features without residual df are not tested; give them the typical prior
        s0[~ok] = float(np.median(s0_ok))
    if np.isinf(d0):
        s2p = s0.copy()
        dft = np.full(len(s2), np.inf)
    else:
        s2p = np.where(ok, (d0 * s0 + df * np.where(ok, s2, 0)) / (d0 + df), s0)
        dft = np.minimum(df + d0, df[ok].sum())
    return EBayes(s0, float(d0), s2p, dft, trend)


def _cov2cor(c):
    d = np.sqrt(np.diag(c))
    with _quiet():
        r = c / np.outer(d, d)
    return np.nan_to_num(r)


def contrast_table(fit, eb, c, features=None, conf=0.95, exact=False):
    """One contrast for every feature: log2fc (the contrast of the coefficients), se, ci_low/ci_high, moderated t,
    df, p, fdr (BH over features with a test), ave_expr, n_obs. A feature whose contrast uses a coefficient it cannot
    estimate (no observations in a group) gets NaN."""
    c = np.asarray(c, float)
    nz = c != 0
    bad = ~np.isfinite(fit.coef[:, nz]).all(1)
    coef0 = np.nan_to_num(fit.coef)
    est = coef0 @ c
    if exact and fit.cov_gene is not None:
        v = np.einsum("p,gpq,q->g", c, fit.cov_gene, c)
    else:
        s = np.nan_to_num(fit.stdev_unscaled) * c[None, :]
        cor = _cov2cor(fit.cov_coefficients)
        v = np.einsum("gp,pq,gq->g", s, cor, s)
    with _quiet():
        se = np.sqrt(v * eb.s2_post)
        t = est / se
        dft = eb.df_total
        p = np.where(np.isinf(dft), 2 * stats.norm.sf(np.abs(t)), 2 * stats.t.sf(np.abs(t), np.where(np.isinf(dft), 1, dft)))
        q = np.where(np.isinf(dft), stats.norm.ppf(0.5 + conf / 2), stats.t.ppf(0.5 + conf / 2, np.where(np.isinf(dft), 1, dft)))
    untestable = bad | ~np.isfinite(se) | (se <= 0) | ~(fit.df_residual > 0)
    for arr in (est, se, t, p):
        arr[untestable] = np.nan
    out = pd.DataFrame({"log2fc": est, "se": se, "ci_low": est - q * se, "ci_high": est + q * se, "t": t,
                        "df": dft, "p": p, "ave_expr": fit.amean, "n_obs": fit.n_obs})
    out.loc[untestable, ["ci_low", "ci_high"]] = np.nan
    out["fdr"] = bh(out["p"].to_numpy())
    if features is not None:
        out.insert(0, "feature", list(features))
    return out


def moderated_f(fit, eb, C):
    """limma's moderated F over several contrasts (columns of C): any difference among them. Returns (F, p)."""
    C = np.asarray(C, float)
    q = C.shape[1]
    cov_c = C.T @ fit.cov_coefficients @ C
    cor_c = _cov2cor(cov_c)
    T = np.column_stack([contrast_table(fit, eb, C[:, j])["t"].to_numpy() for j in range(q)])
    r = np.linalg.matrix_rank(cor_c)
    with _quiet():
        F = np.einsum("gi,ij,gj->g", T, np.linalg.pinv(cor_c), T) / r
        p = stats.f.sf(F, r, np.where(np.isinf(eb.df_total), 1e6, eb.df_total))
    return F, p


# ====================================================================== counts: normalisation and filtering
def tmm_factors(C, ref=None, logratio_trim=0.3, sum_trim=0.05, weighting=True, a_cutoff=-1e10):
    """edgeR's calcNormFactors(method="TMM"): the trimmed mean of M values of each sample against a reference sample
    (the one whose upper-quartile/library-size ratio is closest to the mean), precision-weighted, then scaled so the
    factors multiply to 1. Effective library size = library size x factor."""
    C = np.asarray(C, float)
    C = C[(C > 0).any(1)]
    lib = C.sum(0)
    if ref is None:
        f75 = np.quantile(C, 0.75, axis=0) / lib
        ref = int(np.argmax(np.sqrt(C).sum(0))) if np.median(f75) < 1e-20 else int(np.argmin(np.abs(f75 - f75.mean())))
    f = np.ones(C.shape[1])
    r, nR = C[:, ref], lib[ref]
    for j in range(C.shape[1]):
        o, nO = C[:, j], lib[j]
        with _quiet():
            logR = np.log2((o / nO) / (r / nR))
            absE = (np.log2(o / nO) + np.log2(r / nR)) / 2
            v = (nO - o) / nO / o + (nR - r) / nR / r
        fin = np.isfinite(logR) & np.isfinite(absE) & (absE > a_cutoff)
        lr, ae, vv = logR[fin], absE[fin], v[fin]
        if len(lr) == 0 or np.max(np.abs(lr)) < 1e-6:
            continue
        nn = len(lr)
        loL = math.floor(nn * logratio_trim) + 1
        hiL = nn + 1 - loL
        loS = math.floor(nn * sum_trim) + 1
        hiS = nn + 1 - loS
        rl, rs = stats.rankdata(lr), stats.rankdata(ae)
        keep = (rl >= loL) & (rl <= hiL) & (rs >= loS) & (rs <= hiS)
        if weighting:
            val = np.nansum(lr[keep] / vv[keep]) / np.nansum(1 / vv[keep])
        else:
            val = np.mean(lr[keep])
        f[j] = 2 ** (0 if not np.isfinite(val) else val)
    return f / np.exp(np.mean(np.log(f)))


def filter_by_expr(C, group=None, X=None, lib_size=None, min_count=10, min_total_count=15, large_n=10, min_prop=0.7):
    """edgeR's filterByExpr: keep genes with a CPM above min_count / median library size x 1e6 in at least as many
    samples as the smallest group (or 1/max leverage of the design; above large_n, large_n + min_prop x the excess),
    and at least min_total_count reads in total. Returns (keep mask, info)."""
    C = np.asarray(C, float)
    lib = C.sum(0) if lib_size is None else np.asarray(lib_size, float)
    if group is not None:
        _, n = np.unique(np.asarray(group).astype(str), return_counts=True)
        min_n = float(n[n > 0].min())
    elif X is not None:
        X = np.asarray(X, float)
        h = np.einsum("ij,jk,ik->i", X, np.linalg.pinv(X.T @ X), X)
        min_n = 1.0 / float(h.max())
    else:
        min_n = float(C.shape[1])
    if min_n > large_n:
        min_n = large_n + (min_n - large_n) * min_prop
    cpm = C / lib * 1e6
    cutoff = min_count / float(np.median(lib)) * 1e6
    tol = 1e-14
    keep = ((cpm >= cutoff).sum(1) >= min_n - tol) & (C.sum(1) >= min_total_count - tol)
    return keep, {"min_samples": min_n, "cpm_cutoff": cutoff, "min_count": min_count,
                  "min_total_count": min_total_count, "kept": int(keep.sum()), "of": int(len(keep))}


def log_cpm(C, lib_size, prior=0.5):
    """log2 counts per million with limma-voom's offsets: log2((count + 0.5) / (library + 1) x 1e6)."""
    return np.log2((np.asarray(C, float) + prior) / (np.asarray(lib_size, float) + 1.0) * 1e6)


def choose_lowess_span(n, small_n=50, min_span=0.3, power=1 / 3):
    """limma's chooseLowessSpan: a lowess span that shrinks with the number of genes (1 for <= 50 genes)."""
    if n <= small_n:
        return 1.0
    return min(min_span + (1 - min_span) * (small_n / n) ** power, 1.0)


def voom(C, X, lib_size=None, span="auto"):
    """limma's voom: log-CPM, a linear fit, the lowess trend of sqrt(residual SD) against the mean log count, and a
    precision weight per observation = 1 / trend(fitted log count)^4. span 'auto' chooses the lowess span from the
    number of genes as limma 4 does (chooseLowessSpan; 0.5 was limma's fixed default before). Returns (logcpm,
    weights, info)."""
    from statsmodels.nonparametric.smoothers_lowess import lowess
    C = np.asarray(C, float)
    lib = C.sum(0) if lib_size is None else np.asarray(lib_size, float)
    y = log_cpm(C, lib)
    fit = lm_fit(y, X)
    sx = fit.amean + np.mean(np.log2(lib + 1)) - math.log2(1e6)
    sy = np.sqrt(fit.sigma)
    use = (C.sum(1) > 0) & np.isfinite(sy)
    xs, ys = sx[use], sy[use]
    if span == "auto":
        span = choose_lowess_span(len(xs))
    lo = lowess(ys, xs, frac=span, it=3, delta=0.01 * float(np.ptp(xs)), return_sorted=True)
    lx, inv = np.unique(lo[:, 0], return_inverse=True)
    ly = np.bincount(inv, weights=lo[:, 1]) / np.bincount(inv)
    fitted = np.nan_to_num(fit.coef) @ np.asarray(X, float).T
    fitted_logcount = np.log2(1e-6 * 2 ** fitted * (lib + 1))
    w = 1.0 / np.interp(fitted_logcount, lx, ly) ** 4
    return y, w, {"trend_x": lx, "trend_y": ly, "sx": sx, "sy": sy, "span": span}


# ====================================================================== the NB GLM (counts model)
MIN_DISP = 1e-8


def _nb_loglik(y, mu, alpha):
    """Negative-binomial log-likelihood per observation (alpha broadcast against y)."""
    with _quiet():
        r = 1.0 / alpha
        return (special.gammaln(y + r) - special.gammaln(r) - special.gammaln(y + 1)
                + y * np.log(alpha * mu / (1 + alpha * mu)) - r * np.log1p(alpha * mu))


def _irls(Y, X, off, alpha, beta=None, iters=50, ridge=1e-6, tol=1e-8):
    """NB GLM fits for all features at once with log link and offsets (natural-log coefficients). Returns
    (beta, mu, cov) with cov = (X'WX + ridge)^-1 at convergence."""
    G, n = Y.shape
    p = X.shape[1]
    if beta is None:
        z0 = np.log(Y / np.exp(off)[None, :] + 0.1)
        beta = z0 @ X @ np.linalg.pinv(X.T @ X).T
    a = np.asarray(alpha, float)[:, None]
    lam = ridge * np.eye(p)
    dev_old = np.full(G, np.inf)
    active = np.ones(G, bool)
    for _ in range(iters):
        eta = np.clip(beta @ X.T + off[None, :], -30, 30)
        mu = np.exp(eta)
        w = mu / (1 + a * mu)
        z = eta - off[None, :] + (Y - mu) / mu
        A = np.einsum("np,gn,nq->gpq", X, w, X) + lam
        b = np.einsum("np,gn,gn->gp", X, w, z)
        new = np.linalg.solve(A, b[:, :, None])[:, :, 0]
        beta = np.where(active[:, None], new, beta)
        eta = np.clip(beta @ X.T + off[None, :], -30, 30)
        mu = np.exp(eta)
        dev = -2 * _nb_loglik(Y, mu, a).sum(1)
        conv = np.abs(dev - dev_old) / (np.abs(dev) + 0.1) < tol
        active &= ~conv
        dev_old = dev
        if not active.any():
            break
    eta = np.clip(beta @ X.T + off[None, :], -30, 30)
    mu = np.exp(eta)
    w = mu / (1 + a * mu)
    A = np.einsum("np,gn,nq->gpq", X, w, X) + lam
    return beta, mu, np.linalg.inv(A)


def _apl_grid(Y, mu, X, log_alphas):
    """Cox-Reid adjusted profile log-likelihood with the means fixed, for each feature at each log dispersion:
    features x grid."""
    out = np.empty((Y.shape[0], len(log_alphas)))
    for k, la in enumerate(log_alphas):
        a = math.exp(la)
        ll = _nb_loglik(Y, mu, a).sum(1)
        w = mu / (1 + a * mu)
        A = np.einsum("np,gn,nq->gpq", X, w, X)
        sign, logdet = np.linalg.slogdet(A)
        out[:, k] = ll - 0.5 * np.where(sign > 0, logdet, np.inf)
    return out


def _refine(grid, vals, log_alphas):
    """The maximum of each row with a parabola through the best grid point and its neighbours."""
    j = np.nanargmax(np.where(np.isfinite(vals), vals, -np.inf), axis=1)
    jl, jr = np.clip(j - 1, 0, len(grid) - 1), np.clip(j + 1, 0, len(grid) - 1)
    r = np.arange(len(j))
    y0, y1, y2 = vals[r, jl], vals[r, j], vals[r, jr]
    h = grid[1] - grid[0]
    with _quiet():
        denom = y0 - 2 * y1 + y2
        shift = np.where((jl != j) & (jr != j) & (denom < 0), 0.5 * h * (y0 - y2) / denom, 0.0)
    return grid[j] + np.clip(np.nan_to_num(shift), -h, h)


def _parametric_trend(means, disps):
    """DESeq2's parametric dispersion trend a0 + a1 / mean, fitted by a gamma GLM (identity link) on features whose
    residual ratio is within (1e-4, 15). Returns (a0, a1) or None."""
    import statsmodels.api as sm
    coefs = np.array([0.1, 1.0])
    for _ in range(11):
        resid = disps / (coefs[0] + coefs[1] / means)
        good = (resid > 1e-4) & (resid < 15)
        if good.sum() < 10:
            return None
        Xg = np.column_stack([np.ones(good.sum()), 1 / means[good]])
        try:
            with _quiet():
                fit = sm.GLM(disps[good], Xg, family=sm.families.Gamma(sm.families.links.Identity())).fit(
                    start_params=coefs)
        except Exception:  # noqa: BLE001
            return None
        old, coefs = coefs, np.asarray(fit.params, float)
        if not np.all(coefs > 0):
            return None
        if np.sum(np.log(coefs / old) ** 2) < 1e-6:
            return float(coefs[0]), float(coefs[1])
    return None


def _robust_mom_disp(norm, cells, in3, min_disp=0.04):
    """DESeq2's robustMethodOfMomentsDisp: per cell with >= 3 replicates a trimmed mean and a trimmed, rescaled
    variance of the normalized counts (trim 1/3, 1/4, 1/8 for n = 3, 4-23, more), the largest cell variance, then
    (v - m) / m^2, at least 0.04."""
    def trim_frac(k):
        return 1 / 3 if k <= 3 else (1 / 4 if k <= 23 else 1 / 8)
    var = []
    for c in np.unique(cells[in3]):
        idx = cells == c
        k = int(idx.sum())
        tr = trim_frac(k)
        m = stats.trim_mean(norm[:, idx], tr, axis=1)
        sq = (norm[:, idx] - m[:, None]) ** 2
        scale = 2.04 if k <= 3 else (1.86 if k <= 23 else 1.51)
        var.append(scale * stats.trim_mean(sq, tr, axis=1))
    v = np.max(np.vstack(var), axis=0)
    m = norm.mean(1)
    with _quiet():
        a = (v - m) / m ** 2
    return np.maximum(np.nan_to_num(a, nan=min_disp), min_disp)


def nb_glm(C, X, offset, contrasts, cooks=True, size_factors=None, linear_mu=True):
    """A negative-binomial GLM per gene in DESeq2's manner: a rough moments dispersion, a first fit, gene-wise
    dispersions maximizing the Cox-Reid adjusted profile likelihood (means fixed; a gene whose rough estimate is at
    the lower bound keeps it, as in DESeq2), a parametric trend in the mean
    (a0 + a1/mean; a lowess trend if that fit fails), a log-normal prior around the trend with the variance of the
    gene-wise estimates beyond sampling (at least 0.25), MAP dispersions (gene-wise kept for dispersion outliers
    > 2 SD above the trend), a final fit and Wald tests of each contrast (normal reference). Cook's distances
    flag genes with an outlier count (max Cook's > the 0.99 quantile of F(p, n - p)); their p-values are set to NaN,
    as DESeq2 does with fewer than 7 replicates.

    offset: log effective library size per sample. contrasts: {name: vector over X's columns}. size_factors: the
    normalization factors for the mean of normalized counts (default: the offsets scaled to geometric mean 1).
    linear_mu: for a design of groups only, the means for the dispersion estimates are the group means of the
    normalized counts (at least 0.5), as DESeq2 does; otherwise a first GLM fit.
    Returns ({name: DataFrame(log2fc, se, stat, p, ...)}, info)."""
    C = np.asarray(C, float)
    X = np.asarray(X, float)
    off = np.asarray(offset, float)
    G, n = C.shape
    p = X.shape[1]
    if n <= p:
        raise OmicsError("the NB GLM needs more samples than coefficients")
    sf = np.asarray(size_factors, float) if size_factors is not None else np.exp(off - off.mean())
    norm = C / sf
    base_mean = norm.mean(1)
    # rough dispersions (DESeq2's roughDispEstimate and momentsDispEstimate, the smaller one)
    mu_lm = np.maximum(norm @ X @ np.linalg.pinv(X.T @ X).T @ X.T, 1)
    rough = np.maximum((((norm - mu_lm) ** 2 - mu_lm) / mu_lm ** 2).sum(1) / (n - p), 0)
    xim = float(np.mean(1 / sf))
    with _quiet():
        moments = (norm.var(1, ddof=1) - xim * base_mean) / base_mean ** 2
    max_disp = max(10.0, float(n))
    a0 = np.clip(np.nan_to_num(np.minimum(rough, moments), nan=0.1), MIN_DISP, max_disp)
    beta, mu, _ = _irls(C, X, off, a0)
    groups_only = len(np.unique(X, axis=0)) == p
    if linear_mu and groups_only:                # DESeq2's linearModelMuNormalized for designs of groups only
        mu_n = norm @ X @ np.linalg.pinv(X.T @ X).T @ X.T
        mu_d = np.maximum(mu_n * sf[None, :], 0.5)
    else:
        mu_d = mu
    grid = np.linspace(math.log(MIN_DISP), math.log(max_disp), 121)
    apl = _apl_grid(C, mu_d, X, grid)
    gene_la = _refine(grid, apl, grid)
    gene_disp = np.exp(gene_la)
    # DESeq2 starts its gene-wise line search at the rough estimate; one at the lower bound cannot move (the
    # likelihood is flat in log dispersion there), so that gene keeps the bound and stays out of the trend fit and
    # the prior's variance. Searching the whole grid instead pulls the trend down and makes the tests too liberal.
    gene_disp = np.where(a0 <= 10 * MIN_DISP, MIN_DISP, gene_disp)
    use = gene_disp >= 100 * MIN_DISP
    trend = _parametric_trend(base_mean[use], gene_disp[use]) if use.sum() >= 10 else None
    if trend is not None:
        fit_disp = trend[0] + trend[1] / np.maximum(base_mean, 1e-8)
        trend_kind = f"parametric: {trend[0]:.4g} + {trend[1]:.4g} / mean"
    else:
        from statsmodels.nonparametric.smoothers_lowess import lowess
        lx = np.log(np.maximum(base_mean[use], 1e-8))
        lo = lowess(np.log(gene_disp[use]), lx, frac=0.5, return_sorted=True)
        ux, inv = np.unique(lo[:, 0], return_inverse=True)
        uy = np.bincount(inv, weights=lo[:, 1]) / np.bincount(inv)
        fit_disp = np.exp(np.interp(np.log(np.maximum(base_mean, 1e-8)), ux, uy))
        trend_kind = "lowess of log dispersion on log mean"
    fit_disp = np.clip(fit_disp, MIN_DISP, max_disp)
    resid = np.log(gene_disp[use]) - np.log(fit_disp[use])
    var_log = float(stats.median_abs_deviation(resid, scale="normal") ** 2)
    prior_var = max(var_log - float(special.polygamma(1, (n - p) / 2)), 0.25)
    log_prior = -0.5 * (grid[None, :] - np.log(fit_disp)[:, None]) ** 2 / prior_var
    map_la = _refine(grid, apl + log_prior, grid)
    disp = np.exp(map_la)
    outlier = np.log(gene_disp) > np.log(fit_disp) + 2 * math.sqrt(var_log)
    disp = np.where(outlier, gene_disp, disp)
    beta, mu, cov = _irls(C, X, off, disp, beta=beta)
    info = {"dispersion_trend": trend_kind, "prior_var_log_disp": prior_var, "dispersion_outliers": int(outlier.sum()),
            "median_dispersion": float(np.median(disp))}
    cook_bad = np.zeros(G, bool)
    cells = np.unique(X, axis=0, return_inverse=True)[1].ravel()
    in3 = np.bincount(cells)[cells] >= 3           # Cook's distances count only in cells with >= 3 replicates
    if cooks and n > p and in3.any():
        w = mu / (1 + disp[:, None] * mu)
        H = np.einsum("np,gpq,nq,gn->gn", X, cov, X, w)
        rdisp = _robust_mom_disp(norm, cells, in3)    # DESeq2's robust method-of-moments dispersion for Cook's
        pr2 = (C - mu) ** 2 / (mu + rdisp[:, None] * mu ** 2)
        with _quiet():
            ck = pr2 / p * H / (1 - H) ** 2
        cutoff = float(stats.f.ppf(0.99, p, n - p))
        max_ck = np.nanmax(ck[:, in3], axis=1)
        cook_bad = max_ck > cutoff
        info.update(cooks_cutoff=cutoff, cooks_outliers=int(cook_bad.sum()))
    out = {}
    for name, c in contrasts.items():
        c = np.asarray(c, float)
        est = beta @ c
        with _quiet():
            se = np.sqrt(np.einsum("p,gpq,q->g", c, cov, c))
            z = est / se
            pv = 2 * stats.norm.sf(np.abs(z))
        pv = np.where(cook_bad, np.nan, pv)
        df_ = pd.DataFrame({"log2fc": est / math.log(2), "se": se / math.log(2),
                            "ci_low": (est - 1.959964 * se) / math.log(2), "ci_high": (est + 1.959964 * se) / math.log(2),
                            "stat": z, "p": pv, "base_mean": base_mean, "dispersion": disp,
                            "cooks_outlier": cook_bad})
        out[name] = df_
    return out, info


def independent_filter_padj(p, filt, alpha=0.1, theta=None):
    """DESeq2's independent filtering (results(independentFiltering=TRUE)): BH within the genes whose filter statistic
    (mean of normalized counts) is at or above each of 50 quantiles; the quantile chosen is the first whose number of
    rejections at alpha exceeds the lowess fit's maximum minus the residual SD. Returns (padj, threshold, theta)."""
    from statsmodels.nonparametric.smoothers_lowess import lowess
    p = np.asarray(p, float)
    filt = np.asarray(filt, float)
    if theta is None:
        lower = float(np.mean(filt == 0))
        upper = 0.95 if lower < 0.95 else 1.0
        theta = np.linspace(lower, upper, 50)
    cut = np.quantile(filt, theta)
    padjs = np.full((len(p), len(theta)), np.nan)
    for i, cu in enumerate(cut):
        use = (filt >= cu) & np.isfinite(p)
        if use.any():
            padjs[use, i] = bh(p[use])
    num = np.array([(padjs[:, i] < alpha).sum() for i in range(len(theta))], float)
    if num.max() <= 10:
        j = 0
    else:
        lo = lowess(num, theta, frac=1 / 5, return_sorted=False)
        resid = num[num > 0] - lo[num > 0] if (num > 0).any() else np.array([0.0])
        thresh = lo.max() - math.sqrt(float(np.mean(resid ** 2)))
        above = np.where(num > thresh)[0]
        j = int(above[0]) if len(above) else 0
    return padjs[:, j], float(cut[j]), float(theta[j])


# ====================================================================== effect-size shrinkage (optional)
def normal_shrink(lfc, se, upper_quantile=0.05):
    """Shrink log fold changes toward zero with a normal prior (the empirical-Bayes posterior mean): the prior's
    variance is matched to the upper 5% quantile of |LFC| as DESeq2's betaPrior did (DESeq2 < 1.16); each LFC is
    multiplied by prior / (prior + SE^2). Returns (shrunk LFC, prior SD). Not apeglm/ashr."""
    lfc = np.asarray(lfc, float)
    se = np.asarray(se, float)
    ok = np.isfinite(lfc) & np.isfinite(se)
    if ok.sum() < 10:
        return lfc.copy(), None
    sd = float(np.quantile(np.abs(lfc[ok]), 1 - upper_quantile) / stats.norm.ppf(1 - upper_quantile / 2))
    pv = max(sd ** 2, 1e-6)
    return np.where(ok, lfc * pv / (pv + se ** 2), np.nan), math.sqrt(pv)


# ====================================================================== edgeR quasi-likelihood (counts model)
# edgeR's classic QL pipeline (Lund et al. 2012; Lun, Chen & Smyth 2016; edgeR 3.x estimateDisp + glmQLFit(legacy)
# + glmQLFTest): an NB dispersion trend in the average abundance, NB GLM deviances at that trend, QL dispersions
# (deviance / residual df) squeezed by empirical Bayes toward an abundance trend (robust), and a QL F-test.
EDGER_GRID = np.linspace(-10, 10, 21)          # estimateDisp's grid: dispersion 0.1 x 2^grid
EDGER_PRIOR_COUNT = 0.125                      # glmFit's prior.count for the reported log fold changes
_LOW_VALUE = 1e-10                             # edgeR's floor for the Cox-Reid determinant's diagonal


def _nb_logpmf(Y, mu, alpha):
    """NB log-probabilities with dispersion alpha (G x 1 or scalar); a zero mean with a zero count gives 0."""
    with _quiet():
        r = 1.0 / np.asarray(alpha, float)
        mu = np.asarray(mu, float)
        t = (special.gammaln(Y + r) - special.gammaln(r) - special.gammaln(Y + 1)
             + np.where(Y > 0, Y * np.log(mu / (mu + r)), 0.0) + r * np.log(r / (mu + r)))
    return np.where((mu <= 0) & (Y <= 0), 0.0, t)


def nb_deviance(Y, mu, alpha):
    """Sum over samples of the NB unit deviances (edgeR nbinomDeviance); alpha per feature or scalar."""
    Y = np.asarray(Y, float)
    a = np.asarray(alpha, float)
    a = a[:, None] if a.ndim == 1 else a
    with _quiet():
        r = 1.0 / np.maximum(a, 1e-12)
        t1 = np.where(Y > 0, Y * np.log(Y / np.maximum(mu, 1e-300)), 0.0)
        t2 = (Y + r) * np.log1p((mu - Y) / (Y + r))
        d = 2 * (t1 + t2)
    return np.maximum(np.nan_to_num(d), 0).sum(1)


def _nb_one_group(Y, off, alpha, iters=60, tol=1e-10):
    """Per feature the NB MLE of one log mean with offsets (edgeR mglmOneGroup): Fisher scoring. All-zero rows: -inf."""
    Y = np.asarray(Y, float)
    a = np.broadcast_to(np.asarray(alpha, float), (Y.shape[0],))[:, None]
    tot = Y.sum(1)
    zero = tot <= 0
    with _quiet():
        b = np.where(zero, 0.0, np.log(np.maximum(tot, 1e-300) / np.exp(off).sum()))
    for _ in range(iters):
        mu = np.exp(b[:, None] + off[None, :])
        den = 1 + a * mu
        step = ((Y - mu) / den).sum(1) / (mu / den).sum(1)
        step = np.where(zero, 0.0, np.clip(step, -5, 5))
        b = b + step
        if np.all(np.abs(step) < tol):
            break
    return np.where(zero, -np.inf, b)


def _cells(X):
    """For a design whose distinct rows are as many as its rank (a one-way layout, whatever the coding): the cell of
    each sample and the distinct rows; else None."""
    rows, inv = np.unique(np.round(np.asarray(X, float), 10), axis=0, return_inverse=True)
    if len(rows) == np.linalg.matrix_rank(X):
        return inv.ravel(), rows
    return None


def _nb_fit(Y, X, off, alpha):
    """Fitted means of an NB GLM with fixed dispersions: exact group-wise MLEs for one-way layouts (a group of zeros
    is fitted as 0, as edgeR's mglmOneWay does), else IRLS. Returns (mu, coef or None)."""
    Y = np.asarray(Y, float)
    X = np.asarray(X, float)
    cw = _cells(X)
    if cw is not None:
        cells, rows = cw
        B = np.column_stack([_nb_one_group(Y[:, cells == k], off[cells == k], alpha) for k in range(len(rows))])
        mu = np.exp(B[:, cells] + off[None, :])
        coef = None
        if np.isfinite(B).all():
            coef = np.linalg.lstsq(rows, B.T, rcond=None)[0].T
        return mu, coef
    beta, mu, _ = _irls(Y, X, off, np.broadcast_to(np.asarray(alpha, float), (Y.shape[0],)))
    return mu, beta


def ave_log_cpm(C, lib, prior_count=2.0, dispersion=0.05):
    """edgeR aveLogCPM: log2 CPM of an intercept-only NB fit to the counts plus a library-scaled prior count."""
    lib = np.asarray(lib, float)
    pc = prior_count * lib / lib.mean()
    b = _nb_one_group(np.asarray(C, float) + pc[None, :], np.log(lib + 2 * pc), dispersion)
    return (b + math.log(1e6)) / math.log(2)


def pred_fc(C, X, lib, alpha, prior_count=EDGER_PRIOR_COUNT):
    """edgeR predFC / glmFit(prior.count): coefficients (log2) of the NB GLM fitted to the counts plus a prior count
    scaled by library size (offsets log(lib + 2 x prior)); finite for a group of zeros."""
    lib = np.asarray(lib, float)
    pc = prior_count * lib / lib.mean()
    Yp = np.asarray(C, float) + pc[None, :]
    off = np.log(lib + 2 * pc)
    mu, coef = _nb_fit(Yp, X, off, alpha)
    if coef is None:
        coef, _, _ = _irls(Yp, np.asarray(X, float), off, np.broadcast_to(np.asarray(alpha, float), (Yp.shape[0],)))
    return coef / math.log(2), mu


def _logdet_clamped(A):
    ev = np.linalg.eigvalsh(A)
    return np.log(np.maximum(ev, _LOW_VALUE)).sum(-1)


def _locfit0(L, x, span):
    """Local-constant smoothing of each column of L against x with tricube weights over the nearest span x n
    points (edgeR locfitByCol(degree = 0))."""
    n = len(x)
    k = max(int(math.ceil(span * n)), 2)
    out = np.empty_like(L)
    for s in range(0, n, 512):
        d = np.abs(x[s:s + 512, None] - x[None, :])
        h = np.partition(d, min(k - 1, n - 1), axis=1)[:, min(k - 1, n - 1)]
        h = np.maximum(h, 1e-10)
        w = np.clip(1 - (d / h[:, None]) ** 3, 0, None) ** 3
        out[s:s + 512] = (w @ L) / w.sum(1, keepdims=True)
    return out


def _maximize_interpolant(x, L):
    """Per row, the maximum of the cubic spline through (x, L[row]) (edgeR maximizeInterpolant)."""
    from scipy.interpolate import CubicSpline
    cs = CubicSpline(x, L.T, axis=0)
    fine = np.linspace(x[0], x[-1], 2001)
    vals = cs(fine)
    return fine[np.argmax(vals, axis=0)]


def edger_disp_trend(C, X, lib, ave_logcpm=None, span=None):
    """estimateDisp's trended NB dispersion: Cox-Reid adjusted profile likelihoods of every gene on a grid of
    dispersions, smoothed across genes by abundance (local constant, tricube; span 0.25 + 0.75 (50/n)^(1/3)), each
    gene's maximum. Also the common dispersion. Returns (trended, common, ave_logcpm)."""
    C = np.asarray(C, float)
    X = np.asarray(X, float)
    lib = np.asarray(lib, float)
    off = np.log(lib)
    A = ave_log_cpm(C, lib) if ave_logcpm is None else np.asarray(ave_logcpm, float)
    sel = C.sum(1) >= 5
    Cs = C[sel]
    L = np.empty((len(Cs), len(EDGER_GRID)))
    for j, g in enumerate(EDGER_GRID):
        a = 0.1 * 2.0 ** g
        mu, _ = _nb_fit(Cs, X, off, a)
        w = mu / (1 + a * mu)
        XtWX = np.einsum("np,gn,nq->gpq", X, w, X)
        L[:, j] = _nb_logpmf(Cs, mu, a).sum(1) - 0.5 * _logdet_clamped(XtWX)
    common = 0.1 * 2.0 ** float(_maximize_interpolant(EDGER_GRID, L.sum(0, keepdims=True))[0])
    n = len(Cs)
    if span is None:
        span = 1.0 if n <= 50 else 0.25 + 0.75 * (50 / n) ** (1 / 3)
    m0 = _locfit0(L, A[sel], span)
    tr_sel = 0.1 * 2.0 ** _maximize_interpolant(EDGER_GRID, m0)
    trended = np.empty(len(C))
    trended[sel] = tr_sel
    if (~sel).any():                      # genes below min.row.sum take the trend at their abundance
        o = np.argsort(A[sel])
        trended[~sel] = np.interp(A[~sel], A[sel][o], tr_sel[o])
    return trended, common, A


def resid_df_zeros(zero, X):
    """edgeR .residDF: residual df per gene after removing observations fitted at zero."""
    n, p = X.shape
    nz = zero.sum(1)
    df = np.full(len(zero), float(n - p))
    df[nz == n] = 0.0
    some = (nz > 0) & (nz < n)
    if some.any():
        pats, inv = np.unique(zero[some], axis=0, return_inverse=True)
        vals = np.array([max(n - int(z.sum()) - int(np.linalg.matrix_rank(X[~z])), 0) for z in pats], float)
        df[np.where(some)[0]] = vals[inv.ravel()]
    return df


def _f_logsf(x, df1, df2):
    x = np.asarray(x, float)
    if np.isinf(df2):
        return stats.chi2.logsf(x * df1, df1)
    return stats.f.logsf(x, df1, df2)


def _f_cdf_ppf(p, df1, df2, upper=False, log=False):
    """qf for scalar df2 (Inf: chi-square / df1); p in log scale when log."""
    q = np.exp(p) if log else p
    if np.isinf(df2):
        return (stats.chi2.isf(q, df1) if upper else stats.chi2.ppf(q, df1)) / df1
    return stats.f.isf(q, df1, df2) if upper else stats.f.ppf(q, df1, df2)


def _winsorized_moments(df1, df2, tail):
    """Mean and variance of log F(df1, df2) winsorized at the given tail probabilities (limma)."""
    x, w = np.polynomial.legendre.leggauss(128)
    nodes01, w01 = (x + 1) / 2, w / 2
    fq = np.array([_f_cdf_ppf(tail[0], df1, df2), _f_cdf_ppf(1 - tail[1], df1, df2)])
    zq = np.log(fq)
    q = fq / (1 + fq)
    nodes = q[0] + (q[1] - q[0]) * nodes01
    fn = nodes / (1 - nodes)
    zn = np.log(fn)
    dens = (df1 * stats.chi2.pdf(fn * df1, df1) if np.isinf(df2) else stats.f.pdf(fn, df1, df2)) / (1 - nodes) ** 2
    q21 = q[1] - q[0]
    m = q21 * np.sum(w01 * dens * zn) + np.sum(zq * np.asarray(tail))
    v = q21 * np.sum(w01 * dens * (zn - m) ** 2) + np.sum((zq - m) ** 2 * np.asarray(tail))
    return m, v


def fit_f_dist_robustly(s2, df1, covariate, tail=(0.05, 0.1)):
    """limma fitFDistRobustly (squeezeVar(robust = TRUE)) with an abundance covariate: the prior scale follows a
    lowess trend (span 0.4) of log s2, the prior df is matched to the winsorized variance of the residuals, and
    outlying features get a smaller prior df (df2.shrunk). Returns (scale per feature, df2, df2_shrunk)."""
    from statsmodels.nonparametric.smoothers_lowess import lowess
    from scipy.optimize import brentq
    x = np.asarray(s2, float).copy()
    df1 = np.asarray(df1, float).copy()
    cov = np.asarray(covariate, float)
    n = len(x)
    m = float(np.median(x))
    x = np.maximum(x, m * 1e-12)
    d0, s0, _ = fit_f_dist_general(x, df1, cov)              # the non-robust fit
    if np.any(df1 < df1.max() - 1e-14):                      # move every feature to the largest df1
        dmax = float(df1.max())
        i = df1 < dmax - 1e-14
        s = np.broadcast_to(s0, (n,))[i]
        f = x[i] / s
        d2 = d0 if np.isfinite(d0) else np.inf
        lu = _f_logsf(f, df1[i], d2) if np.isfinite(d2) else stats.chi2.logsf(f * df1[i], df1[i])
        ll = (stats.f.logcdf(f, df1[i], d2) if np.isfinite(d2) else stats.chi2.logcdf(f * df1[i], df1[i]))
        up = lu < ll
        fnew = np.empty_like(f)
        fnew[up] = _f_cdf_ppf(lu[up], dmax, d2, upper=True, log=True)
        fnew[~up] = _f_cdf_ppf(ll[~up], dmax, d2, upper=False, log=True)
        x[i] = fnew * s
        df1v = dmax
    else:
        df1v = float(df1[0])
    z = np.log(x)
    o = np.argsort(cov)
    lo = lowess(z, cov, frac=0.4, it=3, delta=0.01 * float(np.ptp(cov)), return_sorted=False)
    ztrend = lo
    zresid = z - ztrend
    zq = np.quantile(zresid, [tail[0], 1 - tail[1]])
    zw = np.clip(zresid, zq[0], zq[1])
    zwmean = float(zw.mean())
    zwvar = float(np.mean((zw - zwmean) ** 2) * n / (n - 1))
    mInf, vInf = _winsorized_moments(df1v, np.inf, tail)
    if math.log(zwvar / vInf) <= 0:
        s20 = np.exp(ztrend + zwmean - mInf)
        F = np.exp(z - (ztrend + zwmean - mInf))
        tailp = stats.chi2.sf(F * df1v, df1v)
        r = stats.rankdata(F)
        pno = np.minimum(tailp / ((n - r + 0.5) / n), 1)
        shr = np.full(n, np.inf)
        oo = pno < 1
        if oo.any():
            shr[oo] = pno[oo] * n * df1v
            od = np.argsort(tailp)
            shr[od] = np.maximum.accumulate(shr[od])
        return s20, np.inf, shr

    def fun(u):
        mm, vv = _winsorized_moments(df1v, u / (1 - u), tail)
        return math.log(zwvar / vv)
    # fun increases with df2 (fun(1) > 0 here); bracket the root on a grid of df2 from 0.5 to 1e6
    grid = [d / (1 + d) for d in (0.5, 1, 2, 4, 8, 16, 32, 64, 128, 512, 2048, 1e4, 1e5, 1e6)]
    vals = [fun(u) for u in grid]
    j = next((i for i, v in enumerate(vals) if np.isfinite(v) and v > 0), None)
    if j is None:
        u = grid[-1]
    elif j == 0:
        u = grid[0]
    else:
        u = brentq(fun, grid[j - 1], grid[j], xtol=1e-12)
    df2 = u / (1 - u)
    mm, _ = _winsorized_moments(df1v, df2, tail)
    ztc = ztrend + zwmean - mm
    s20 = np.exp(ztc)
    F = np.exp(z - ztc)
    logtail = stats.f.logsf(F, df1v, df2)
    r = stats.rankdata(F)
    lpno = np.minimum(logtail - (np.log(n - r + 0.5) - math.log(n)), 0)
    pno = np.exp(lpno)
    pout = -np.expm1(lpno)
    if np.any(lpno < 0):
        mlt = float(logtail.min())
        if not np.isfinite(mlt):
            shr = pno * df2
        else:
            dout = math.log(0.5) / mlt * df2
            nl = float(stats.f.logsf(F.max(), df1v, dout))
            dout = math.log(0.5) / nl * dout
            shr = pno * df2 + pout * dout
        od = np.argsort(logtail, kind="stable")
        dfo = shr[od]
        cm = np.cumsum(dfo) / np.arange(1, n + 1)
        imin = int(np.argmin(cm))
        dfo[:imin + 1] = cm[imin]
        shr[od] = np.maximum.accumulate(dfo)
    else:
        shr = np.full(n, df2)
    del o
    return s20, df2, shr


def _null_basis(c):
    """Columns spanning the coefficients orthogonal to the contrast(s) c (p x q): the reduced model's design is
    X @ basis (edgeR glmLRT's reparametrization)."""
    c = np.atleast_2d(np.asarray(c, float).T).T
    u, s, vt = np.linalg.svd(c.T)
    r = int((s > 1e-10).sum())
    return vt[r:].T


def edger_ql(C, X, lib, contrasts, robust=True, prior_count=EDGER_PRIOR_COUNT, poisson_bound=True):
    """edgeR's quasi-likelihood F-test (estimateDisp(robust) -> glmQLFit(robust, legacy) -> glmQLFTest) per contrast.

    C: genes x samples counts; X: design; lib: effective library sizes (library x TMM factor); contrasts:
    {name: vector over X's columns}. Steps: the trended NB dispersion (edger_disp_trend); NB GLM deviances at it;
    residual df less the observations fitted at zero; QL dispersions deviance / df squeezed toward an abundance
    trend (limma squeezeVar, robust); per contrast the LR statistic of the reduced model, F = LR / df / s2_post on
    (df, df_prior + df_residual) df, p not below the Poisson-variance LR p-value. log2fc: glmFit's prior-count
    coefficients (prior.count 0.125 scaled by library size), so a gene with a group of zeros gets a finite, shrunk
    value. se / CI: Wald approximations from the prior-count fit's NB information scaled by s2_post.
    Returns ({name: DataFrame}, info)."""
    C = np.asarray(C, float)
    X = np.asarray(X, float)
    lib = np.asarray(lib, float)
    G, n = C.shape
    p = np.linalg.matrix_rank(X)
    if n <= p:
        raise OmicsError("the QL model needs more samples than coefficients")
    off = np.log(lib)
    disp, common, A = edger_disp_trend(C, X, lib)
    mu, _ = _nb_fit(C, X, off, disp)
    dev = nb_deviance(C, mu, disp)
    zero = (C < 1e-4) & (mu < 1e-4)
    dfr = resid_df_zeros(zero, X)
    with _quiet():
        s2 = np.where(dfr > 0, dev / np.where(dfr > 0, dfr, 1), 0.0)
    s2 = np.maximum(s2, 0)
    ok = dfr > 0
    s0 = np.empty(G)
    d0 = np.empty(G)
    if robust:
        sc, df2, shr = fit_f_dist_robustly(s2[ok], dfr[ok], A[ok])
        s0[ok], d0[ok] = sc, shr
    else:
        df2, sc, _ = fit_f_dist_general(s2[ok], dfr[ok], A[ok])
        s0[ok], d0[ok] = np.broadcast_to(sc, (int(ok.sum()),)), df2
    if (~ok).any():
        oa = np.argsort(A[ok])
        s0[~ok] = np.exp(np.interp(A[~ok], A[ok][oa], np.log(s0[ok][oa])))
        d0[~ok] = df2
    with _quiet():
        s2post = np.where(np.isinf(d0), s0, (d0 * s0 + dfr * s2) / (d0 + dfr))
    dft = np.minimum(d0 + dfr, G * (n - p))
    coef2, mu_pc = pred_fc(C, X, lib, disp, prior_count)
    below = ((1 + mu * disp[:, None]) * s2post[:, None] < 1).any(1) if poisson_bound else np.zeros(G, bool)
    out = {}
    for name, c in contrasts.items():
        c = np.asarray(c, float)
        N = _null_basis(c)
        X0 = X @ N
        mu0, _ = _nb_fit(C, X0, off, disp)
        lr = np.maximum(nb_deviance(C, mu0, disp) - dev, 0)
        ndf = 1
        with _quiet():
            F = lr / ndf / s2post
            pv = stats.f.sf(F, ndf, dft)
        if below.any():
            mp, _ = _nb_fit(C[below], X, off, np.full(int(below.sum()), 1e-12))
            mp0, _ = _nb_fit(C[below], X0, off, np.full(int(below.sum()), 1e-12))
            lrp = np.maximum(nb_deviance(C[below], mp0, 1e-12) - nb_deviance(C[below], mp, 1e-12), 0)
            pv[below] = np.maximum(pv[below], stats.chi2.sf(lrp, ndf))
        lfc = coef2 @ c
        w = mu_pc / (1 + disp[:, None] * mu_pc)
        XtWX = np.einsum("np,gn,nq->gpq", X, w, X)
        cov = np.linalg.pinv(XtWX)
        with _quiet():
            se = np.sqrt(np.einsum("p,gpq,q->g", c, cov, c) * s2post) / math.log(2)
            qt = stats.t.ppf(0.975, np.where(np.isfinite(dft) & (dft > 0), dft, 1e6))
        out[name] = pd.DataFrame({"log2fc": lfc, "se": se, "ci_low": lfc - qt * se, "ci_high": lfc + qt * se,
                                  "t": np.sign(lfc) * np.sqrt(F), "F": F, "df": dft, "p": pv, "fdr": bh(pv),
                                  "ave_expr": A, "dispersion": disp, "ql_dispersion": s2post,
                                  "zero_group": zero_group_mask(C, X, c)})
    info = {"common_dispersion": float(common), "median_dispersion": float(np.median(disp)),
            "dispersion_trend": "edgeR estimateDisp trend (local constant in average log CPM)",
            "prior_df": float(np.median(d0[ok])) if ok.any() else None, "prior_df_robust": bool(robust),
            "ql_df2": float(df2) if np.isfinite(df2) else None}
    return out, info


def zero_group_mask(C, X, c):
    """Genes whose counts are all zero in a group the contrast compares (columns of X with a non-zero weight in c,
    for indicator-coded groups)."""
    C = np.asarray(C, float)
    X = np.asarray(X, float)
    m = np.zeros(C.shape[0], bool)
    for j in np.where(np.asarray(c, float) != 0)[0]:
        idx = X[:, j] != 0
        if idx.any() and set(np.unique(X[:, j])) <= {0.0, 1.0}:
            m |= (C[:, idx] <= 0).all(1)
    return m


# ====================================================================== quantile normalisation (proteomics option)
def normalize_quantiles(A):
    """limma normalizeQuantiles: every column (sample) gets the same distribution, the mean of the columns' sorted
    values; missing values stay missing and a column with fewer observations is interpolated onto the common
    quantile grid; ties get the mean of their quantiles. A: features x samples. Returns a new array."""
    A = np.array(A, float)
    n, m = A.shape
    if n < 2 or m < 2:
        return A
    ok = np.isfinite(A)
    nobs = ok.sum(0)
    grid = np.arange(n) / (n - 1)
    S = np.full((n, m), np.nan)
    for j in range(m):
        s = np.sort(A[ok[:, j], j])
        if nobs[j] == 0:
            continue
        S[:, j] = s if nobs[j] == n else np.interp(grid, np.arange(nobs[j]) / max(nobs[j] - 1, 1), s)
    target = np.nanmean(S, axis=1)
    for j in range(m):
        if nobs[j] == 0:
            continue
        r = stats.rankdata(A[ok[:, j], j])
        A[ok[:, j], j] = np.interp((r - 1) / max(nobs[j] - 1, 1), grid, target)
    return A
