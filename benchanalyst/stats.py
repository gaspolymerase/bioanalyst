"""Statistics with the test fixed by the design, not chosen after seeing the data.

| design       | test                                   | effect size and interval              |
| ------------ | -------------------------------------- | ------------------------------------- |
| two_group    | Welch t-test                           | difference of means, 95% CI; Hedges g |
| multi_group  | one-way ANOVA, then Tukey HSD          | eta squared; pairwise diffs with CIs  |
| paired       | paired t-test (pairs by subject)       | mean paired difference, 95% CI; d_z   |
| repeated     | linear mixed model, random intercept   | group coefficient, 95% CI             |
|              | per subject (statsmodels MixedLM)      |                                       |
| two_group_rank | Mann-Whitney U                       | Hodges-Lehmann shift, 95% CI; rank-biserial r |
| paired_rank  | Wilcoxon signed-rank (pairs by subject)| Hodges-Lehmann pseudo-median, 95% CI; r |
| multi_group_rank | Kruskal-Wallis, then Dunn (Holm)   | epsilon squared; pairwise median diffs |

Every parametric design also gets a `sensitivity` result next to the main one: the rank-based counterpart
(Mann-Whitney, Wilcoxon, Kruskal-Wallis), an exact permutation p for two_group and paired when n is small, and for
repeated a test on the per-subject means when subjects are nested in groups. stats_audit.py flags results that
depend on which of these is used.

compare(transform=...) tests on a log, log2, log10 or logit scale and reports differences back-transformed as ratios
(odds ratios) with CIs; compare_censored() handles values outside the quantifiable range (<LLOQ / >ULOQ) by ranking
them at the extremes, substituting LLOQ/2 with a sensitivity check, modelling them as censored (Tobit), or excluding
them with a warning. Mixed models (repeated, mixed_model) take p-values and CIs from a t reference with Satterthwaite
degrees of freedom (between-within where it cannot be computed; t_reference); the Wald z results are kept as p_z.

The unit of replication is the sample the caller passes (an animal, a donor,
a well), never an event or a cell. Fewer than 3 replicates in a group is a
`block` finding: no p-value is computed.
"""

import math
import re

import numpy as np
from scipy import stats as sps

from .findings import Finding

DESIGNS = ("two_group", "multi_group", "paired", "repeated", "two_group_rank", "paired_rank", "multi_group_rank")
RANK_DESIGNS = ("two_group_rank", "paired_rank", "multi_group_rank")
PAIRED_DESIGNS = ("paired", "paired_rank")
MIN_REPLICATES = 3


class StatsError(ValueError):
    pass


def _ci_welch(a, b, alpha=0.05):
    va, vb = np.var(a, ddof=1) / len(a), np.var(b, ddof=1) / len(b)
    se = math.sqrt(va + vb)
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1)) if se > 0 else len(a) + len(b) - 2
    t = sps.t.ppf(1 - alpha / 2, df)
    d = float(np.mean(b) - np.mean(a))
    return d, d - t * se, d + t * se


def shapiro_p(v):
    """Shapiro-Wilk normality p of one group's values, or None when it cannot be computed (fewer than 3 values, or
    all equal). With a handful of samples the test has little power: a large p is not proof of normality."""
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 3 or np.ptp(v) == 0:
        return None
    return float(sps.shapiro(v).pvalue)


def hedges_g(a, b):
    na, nb = len(a), len(b)
    sp = math.sqrt(((na - 1) * np.var(a, ddof=1) + (nb - 1) * np.var(b, ddof=1)) / (na + nb - 2))
    if sp == 0:
        return float("nan")
    g = (np.mean(b) - np.mean(a)) / sp
    return float(g * (1 - 3 / (4 * (na + nb) - 9)))



# ------------------------------------------------------------------ rank-based tests and their intervals
EXACT_MAX_CELLS = 2500      # exact Mann-Whitney null distribution up to m * n pairs, then the normal approximation
PERMUTATION_MAX = 20000     # exact permutation p only when there are at most this many relabelings


def _rank_sum_pmf(m, n):
    """Null distribution of the Mann-Whitney U (no ties) for sample sizes m, n: pmf over u = 0 .. m*n."""
    N = m + n
    maxs = sum(range(N - m + 1, N + 1))
    c = np.zeros((m + 1, maxs + 1))
    c[0, 0] = 1.0
    for k in range(1, N + 1):
        for j in range(min(k, m), 0, -1):
            if k <= maxs:
                c[j, k:] += c[j - 1, :maxs + 1 - k]
    w = c[m]
    off = m * (m + 1) // 2
    u = w[off:off + m * n + 1]
    return u / u.sum()


def _signed_rank_pmf(n):
    """Null distribution of the Wilcoxon signed-rank T+ (no ties, no zeros) for n pairs: pmf over 0 .. n(n+1)/2."""
    M = n * (n + 1) // 2
    d = np.zeros(M + 1)
    d[0] = 1.0
    for k in range(1, n + 1):
        d[k:] = d[k:] + d[:M + 1 - k].copy()
    return d / d.sum()


def _ci_rank(sorted_est, pmf, normal_sd, alpha=0.05):
    """Confidence interval from sorted pairwise differences or Walsh averages: [D_(k), D_(M-k+1)] with k the largest
    integer such that P(stat <= k-1) <= alpha/2 (exact pmf when given, else the normal approximation). None when the
    sample is too small for any such k (the interval would be the whole range)."""
    M = len(sorted_est)
    if pmf is not None:
        cdf = np.cumsum(pmf)
        k = int(np.searchsorted(cdf, alpha / 2 + 1e-12, side="right"))   # number of u values with cdf <= alpha/2
    else:
        k = int(math.floor(M / 2 - sps.norm.ppf(1 - alpha / 2) * normal_sd))
    if k < 1 or k > M - k + 1:
        return None, None
    return float(sorted_est[k - 1]), float(sorted_est[M - k])


def hodges_lehmann(a, b, alpha=0.05):
    """Two-sample Hodges-Lehmann shift (median of all b_j - a_i) with its Moses confidence interval."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = np.sort(np.subtract.outer(b, a).ravel())
    m, n = len(a), len(b)
    pmf = _rank_sum_pmf(m, n) if m * n <= EXACT_MAX_CELLS else None
    lo, hi = _ci_rank(d, pmf, math.sqrt(m * n * (m + n + 1) / 12))
    return float(np.median(d)), lo, hi


def pseudo_median(diff, alpha=0.05):
    """One-sample Hodges-Lehmann estimate (median of the Walsh averages) with its signed-rank confidence interval."""
    x = np.asarray(diff, float)
    n = len(x)
    i, j = np.triu_indices(n)
    w = np.sort((x[i] + x[j]) / 2)
    pmf = _signed_rank_pmf(n) if n <= 60 else None
    lo, hi = _ci_rank(w, pmf, math.sqrt(n * (n + 1) * (2 * n + 1) / 24))
    return float(np.median(w)), lo, hi


def min_attainable_p(design, n):
    """The smallest two-sided p a rank test can give at these sample sizes (no ties): with 3 per group a
    Mann-Whitney test cannot reach p < 0.05, whatever the data."""
    if design == "two_group_rank":
        m, k = n
        return float(min(1.0, 2 / math.comb(m + k, m)))
    if design == "paired_rank":
        return float(min(1.0, 2 / 2 ** n))
    return None


def permutation_p(a, b):
    """Exact two-sided permutation p for the difference of means (every relabeling of the pooled values), or None
    when there are more than PERMUTATION_MAX relabelings."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    pooled = np.concatenate([a, b])
    N, m = len(pooled), len(a)
    if math.comb(N, m) > PERMUTATION_MAX:
        return None
    from itertools import combinations
    idx = np.array(list(combinations(range(N), m)))
    tot = pooled.sum()
    sa = pooled[idx].sum(axis=1)
    stat = np.abs((tot - sa) / (N - m) - sa / m)
    obs = abs(b.mean() - a.mean())
    return float(np.mean(stat >= obs - 1e-12 * max(1.0, abs(obs))))


def sign_flip_p(diff):
    """Exact two-sided sign-flip permutation p for the mean paired difference, or None above 16 pairs."""
    x = np.asarray(diff, float)
    n = len(x)
    if n > 16:
        return None
    signs = 1 - 2 * ((np.arange(2 ** n)[:, None] >> np.arange(n)) & 1)
    stat = np.abs((signs * x).mean(axis=1))
    obs = abs(x.mean())
    return float(np.mean(stat >= obs - 1e-12 * max(1.0, obs)))


def p_adjust(ps, method="holm"):
    """Holm (family-wise error) or Benjamini-Hochberg ("bh", false discovery rate) adjusted p-values, in the input
    order. Non-finite p-values are left out of the family and returned as they are."""
    ps = [float(p) if p is not None else float("nan") for p in ps]
    idx = [i for i, p in enumerate(ps) if math.isfinite(p)]
    out = list(ps)
    m = len(idx)
    if not m:
        return out
    order = sorted(idx, key=lambda i: ps[i])
    if method == "holm":
        run = 0.0
        for r, i in enumerate(order):
            run = max(run, min(1.0, (m - r) * ps[i]))
            out[i] = run
    elif method == "bh":
        run = 1.0
        for r in range(m - 1, -1, -1):
            i = order[r]
            run = min(run, ps[i] * m / (r + 1))
            out[i] = min(1.0, run)
    else:
        raise StatsError("method must be holm or bh")
    return out


def dunn(data, levels):
    """Dunn's pairwise test after Kruskal-Wallis (mean ranks of the pooled sample, tie-corrected), Holm-adjusted."""
    allv = np.concatenate([data[g] for g in levels])
    ranks = sps.rankdata(allv)
    N = len(allv)
    _, t = np.unique(allv, return_counts=True)
    tie = float((t ** 3 - t).sum()) / (12 * (N - 1)) if N > 1 else 0.0
    mr, pos = {}, 0
    for g in levels:
        k = len(data[g])
        mr[g] = float(ranks[pos:pos + k].mean())
        pos += k
    rows = []
    for i in range(len(levels)):
        for j in range(i + 1, len(levels)):
            a, b = levels[i], levels[j]
            var = (N * (N + 1) / 12 - tie) * (1 / len(data[a]) + 1 / len(data[b]))
            z = (mr[b] - mr[a]) / math.sqrt(var) if var > 0 else 0.0
            rows.append({"contrast": f"{b} - {a}", "difference": float(np.median(data[b]) - np.median(data[a])),
                         "mean_rank_difference": mr[b] - mr[a], "z": float(z),
                         "p": float(2 * sps.norm.sf(abs(z)))})
    for r, pa in zip(rows, p_adjust([r["p"] for r in rows], "holm")):
        r["p_adj"] = float(pa)
    return rows


def _sensitivity(design, data, levels, diff=None, subj_df=None):
    """The rank-based (and, for small n, permutation) counterpart of a parametric result, stored next to it."""
    out = {}
    if design == "two_group":
        a, b = data[levels[0]], data[levels[1]]
        u = sps.mannwhitneyu(b, a, alternative="two-sided")
        hl, lo, hi = hodges_lehmann(a, b)
        out.update(rank_test="Mann-Whitney U test", rank_p=float(u.pvalue),
                   rank_min_p=min_attainable_p("two_group_rank", (len(a), len(b))),
                   shift=hl, shift_ci_low=lo, shift_ci_high=hi)
        pp = permutation_p(a, b)
        if pp is not None:
            out.update(permutation_p=pp, permutation="exact, difference of means")
    elif design == "paired":
        if np.allclose(diff, 0):
            return out
        w = sps.wilcoxon(diff)
        pm, lo, hi = pseudo_median(diff)
        out.update(rank_test="Wilcoxon signed-rank test", rank_p=float(w.pvalue),
                   rank_min_p=min_attainable_p("paired_rank", len(diff)), shift=pm, shift_ci_low=lo, shift_ci_high=hi)
        pp = sign_flip_p(diff)
        if pp is not None:
            out.update(permutation_p=pp, permutation="exact sign-flip, mean paired difference")
    elif design == "multi_group":
        allv = np.concatenate([data[g] for g in levels])
        if np.ptp(allv) > 0:
            out.update(rank_test="Kruskal-Wallis test", rank_p=float(sps.kruskal(*[data[g] for g in levels]).pvalue))
    elif design == "repeated" and subj_df is not None:
        # subjects nested in groups (each subject in one group): the per-subject means are the independent units
        per = subj_df.groupby("subject").group.nunique()
        if len(per) and int(per.max()) == 1:
            means = subj_df.groupby(["group", "subject"], observed=True).y.mean().reset_index()
            sm = {g: means.loc[means.group == g, "y"].to_numpy(float) for g in levels}
            if min(len(v) for v in sm.values()) >= MIN_REPLICATES:
                if len(levels) == 2:
                    p = sps.ttest_ind(sm[levels[1]], sm[levels[0]], equal_var=False).pvalue
                    out.update(subject_means_test="Welch t-test on per-subject means", subject_means_p=float(p))
                else:
                    p = sps.f_oneway(*[sm[g] for g in levels]).pvalue
                    out.update(subject_means_test="one-way ANOVA on per-subject means", subject_means_p=float(p))
    return out


def _compare_core(values: dict, groups: dict, design="two_group", subjects: dict | None = None, order=None,
                  df_method=None):
    """compare() on values already on the scale tested (see compare)."""
    if design not in DESIGNS:
        raise StatsError(f"design must be one of {DESIGNS}")
    findings = []
    s = [k for k in values if k in groups and values[k] is not None and np.isfinite(values[k])]
    missing = [k for k in values if k not in groups]
    if missing:
        findings.append(Finding("stats.samples_without_group", "warn",
                                f"{missing} have values but no group; they were left out.", missing))
    levels = list(order) if order else sorted({groups[k] for k in s})
    data = {g: np.array([values[k] for k in s if groups[k] == g], dtype=float) for g in levels}
    n = {g: int(len(v)) for g, v in data.items()}
    res = {"design": design, "groups": levels, "n": n,
           "means": {g: float(np.mean(v)) if len(v) else None for g, v in data.items()},
           "sds": {g: float(np.std(v, ddof=1)) if len(v) > 1 else None for g, v in data.items()},
           "medians": {g: float(np.median(v)) if len(v) else None for g, v in data.items()}}
    small = [g for g, k in n.items() if k < MIN_REPLICATES]
    if len(levels) < 2:
        raise StatsError(f"need at least 2 groups, found {levels}")
    if small and design != "repeated":
        findings.append(Finding(
            "stats.too_few_replicates", "block",
            f"groups {small} have fewer than {MIN_REPLICATES} independent samples ({n}); no test was run. "
            "Report the per-sample values descriptively.", [], {"n": n}))
        res["tested"] = False
        return res, findings
    if design == "two_group":
        if len(levels) != 2:
            raise StatsError(f"two_group needs exactly 2 groups, found {levels}")
        a, b = data[levels[0]], data[levels[1]]
        t = sps.ttest_ind(b, a, equal_var=False)
        d, lo, hi = _ci_welch(a, b)
        res.update(test="Welch t-test", statistic=float(t.statistic), p=float(t.pvalue),
                   effect={"difference": d, "ci_low": lo, "ci_high": hi, "hedges_g": hedges_g(a, b),
                           "contrast": f"{levels[1]} - {levels[0]}"})
    elif design == "multi_group":
        f = sps.f_oneway(*[data[g] for g in levels])
        allv = np.concatenate([data[g] for g in levels])
        ss_b = sum(len(v) * (np.mean(v) - allv.mean()) ** 2 for v in data.values())
        ss_t = ((allv - allv.mean()) ** 2).sum()
        tk = sps.tukey_hsd(*[data[g] for g in levels])
        ci = tk.confidence_interval()
        pairs = []
        for i in range(len(levels)):
            for j in range(i + 1, len(levels)):
                pairs.append({"contrast": f"{levels[j]} - {levels[i]}",
                              "difference": float(np.mean(data[levels[j]]) - np.mean(data[levels[i]])),
                              "ci_low": float(-ci.high[i, j]), "ci_high": float(-ci.low[i, j]),
                              "p_adj": float(tk.pvalue[i, j])})
        res.update(test="one-way ANOVA + Tukey HSD", statistic=float(f.statistic), p=float(f.pvalue),
                   effect={"eta_squared": float(ss_b / ss_t) if ss_t else float("nan")}, pairwise=pairs)
    elif design in PAIRED_DESIGNS:
        if len(levels) != 2 or not subjects:
            raise StatsError(f"{design} needs 2 groups and a subject for every sample")
        by = {}
        for k in s:
            by.setdefault(subjects.get(k), {})[groups[k]] = values[k]
        pairs = [(v[levels[0]], v[levels[1]]) for v in by.values() if levels[0] in v and levels[1] in v]
        if len(pairs) < MIN_REPLICATES:
            findings.append(Finding("stats.too_few_replicates", "block",
                                    f"only {len(pairs)} complete pairs; no test was run.", [], {}))
            res["tested"] = False
            return res, findings
        a, b = np.array(pairs).T
        diff = b - a
    if design == "paired_rank":
        nz = int(np.sum(diff != 0))
        if nz == 0:
            st, pv = 0.0, 1.0
        else:
            w = sps.wilcoxon(diff)
            st, pv = float(w.statistic), float(w.pvalue)
        rk = sps.rankdata(np.abs(diff[diff != 0]))
        tp, tm = float(rk[diff[diff != 0] > 0].sum()), float(rk[diff[diff != 0] < 0].sum())
        pm, lo, hi = pseudo_median(diff)
        res.update(test="Wilcoxon signed-rank test", statistic=st, p=pv, n_pairs=len(pairs),
                   min_attainable_p=min_attainable_p("paired_rank", max(nz, 1)),
                   effect={"difference": pm, "ci_low": lo, "ci_high": hi, "estimate": "Hodges-Lehmann pseudo-median",
                           "rank_biserial": (tp - tm) / (tp + tm) if tp + tm else 0.0,
                           "contrast": f"{levels[1]} - {levels[0]}"})
    elif design == "two_group_rank":
        if len(levels) != 2:
            raise StatsError(f"two_group_rank needs exactly 2 groups, found {levels}")
        a, b = data[levels[0]], data[levels[1]]
        u = sps.mannwhitneyu(b, a, alternative="two-sided")
        hl, lo, hi = hodges_lehmann(a, b)
        res.update(test="Mann-Whitney U test", statistic=float(u.statistic), p=float(u.pvalue),
                   min_attainable_p=min_attainable_p("two_group_rank", (len(a), len(b))),
                   effect={"difference": hl, "ci_low": lo, "ci_high": hi, "estimate": "Hodges-Lehmann shift",
                           "rank_biserial": float(2 * u.statistic / (len(a) * len(b)) - 1),
                           "contrast": f"{levels[1]} - {levels[0]}"})
    elif design == "multi_group_rank":
        allv = np.concatenate([data[g] for g in levels])
        if np.ptp(allv) == 0:
            h, pv = 0.0, 1.0
        else:
            k = sps.kruskal(*[data[g] for g in levels])
            h, pv = float(k.statistic), float(k.pvalue)
        res.update(test="Kruskal-Wallis test + Dunn's test (Holm)", statistic=h, p=pv,
                   effect={"epsilon_squared": h / (len(allv) - 1) if len(allv) > 1 else float("nan")},
                   pairwise=dunn(data, levels))
    elif design == "paired":
        t = sps.ttest_rel(b, a)
        se = np.std(diff, ddof=1) / math.sqrt(len(diff))
        q = sps.t.ppf(0.975, len(diff) - 1)
        res.update(test="paired t-test", statistic=float(t.statistic), p=float(t.pvalue), n_pairs=len(pairs),
                   effect={"difference": float(diff.mean()), "ci_low": float(diff.mean() - q * se),
                           "ci_high": float(diff.mean() + q * se),
                           "d_z": float(diff.mean() / np.std(diff, ddof=1)) if np.std(diff, ddof=1) else float("nan"),
                           "contrast": f"{levels[1]} - {levels[0]}"})
    elif design == "repeated":
        import pandas as pd
        import statsmodels.formula.api as smf
        if not subjects:
            raise StatsError("repeated needs a subject for every sample")
        df = pd.DataFrame({"y": [values[k] for k in s], "group": [groups[k] for k in s],
                           "subject": [subjects.get(k) for k in s]})
        n_subj = df.groupby("group").subject.nunique().to_dict()
        res["n_subjects"] = {str(k): int(v) for k, v in n_subj.items()}
        if min(n_subj.get(g, 0) for g in levels) < MIN_REPLICATES:
            findings.append(Finding("stats.too_few_replicates", "block",
                                    f"fewer than {MIN_REPLICATES} subjects in a group ({n_subj}); no test was run.",
                                    [], {"n_subjects": n_subj}))
            res["tested"] = False
            return res, findings
        df["group"] = pd.Categorical(df.group, categories=levels)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = smf.mixedlm("y ~ group", df, groups=df["subject"]).fit()
        terms = [t for t in fit.params.index if t.startswith("group")]
        tref = t_reference(fit, df_method=df_method or "satterthwaite")
        eff = {t: tref["terms"][t] for t in terms}
        res.update(test="linear mixed model (random intercept per subject)", effect=eff,
                   p=float(min(eff[t]["p"] for t in terms)) if terms else float("nan"),
                   p_z=float(min(eff[t]["p_z"] for t in terms)) if terms else float("nan"),
                   inference=tref["inference"], df_between=tref["df_between"], df_method=tref["df_method"])
        if df_method:
            res["df_option"] = df_method
    try:                     # the rank-based / permutation counterpart of a parametric result (never fatal)
        if design not in RANK_DESIGNS:
            sens = _sensitivity(design, data, levels, diff if design == "paired" else None,
                                df if design == "repeated" else None)
            if sens:
                res["sensitivity"] = sens
    except (ValueError, ArithmeticError, np.linalg.LinAlgError):
        pass
    # the normality the t-tests and the ANOVA assume, per group (paired: of the within-pair differences)
    if design in ("two_group", "multi_group"):
        norm = {g: shapiro_p(data[g]) for g in levels}
    elif design == "paired":
        norm = {"differences": shapiro_p(diff)}
    else:
        norm = {}
    res["normality"] = {k: v for k, v in norm.items() if v is not None}
    res["tested"] = True
    return res, findings


# ------------------------------------------------------------------ mixed models: small-sample t reference
T_INFERENCE_BW = ("t reference with between-within degrees of freedom (between-subject terms, and terms with a random "
                  "slope: subjects minus between-subject fixed effects; other within-subject terms: observations minus "
                  "subjects minus within-subject fixed effects); the Wald z results are kept as p_z")
T_INFERENCE = T_INFERENCE_BW        # the old name, kept importable
T_INFERENCE_SATT = ("t reference with Satterthwaite degrees of freedom computed from the REML fit (as lmerTest); the "
                    "Wald z results are kept as p_z")


class _Reml:
    """The REML deviance of a statsmodels MixedLM model (random effects per group, no variance components) as a
    function of lme4's variance parameters (the relative Cholesky factor of the random-effects covariance, row-wise
    lower triangle, and the residual SD), with the fixed effects' covariance (X'V^-1 X)^-1 at those parameters. Uses
    per-group cross-products and the Woodbury identity, so large groups cost nothing extra."""

    def __init__(self, fit):
        m = fit.model
        if getattr(m, "k_vc", 0):
            raise StatsError("variance components are not supported")
        self.q, self.p = int(m.k_re), int(m.k_fe)
        self.blocks = []
        for X, Z, y in zip(m.exog_li, m.exog_re_li, m.endog_li):
            X, Z, y = np.asarray(X, float), np.asarray(Z, float), np.asarray(y, float)
            self.blocks.append((X.T @ X, X.T @ Z, Z.T @ Z, X.T @ y, Z.T @ y, float(y @ y), len(y)))
        psi, s2 = np.asarray(fit.cov_re, float), float(fit.scale)
        self.tri = np.tril_indices(self.q)
        try:
            lc = np.linalg.cholesky(psi / s2 + 1e-12 * np.eye(self.q))
        except np.linalg.LinAlgError:
            lc = np.zeros((self.q, self.q))
        self.start = np.r_[lc[self.tri], math.sqrt(s2)]

    def _parts(self, vp):
        lam = np.zeros((self.q, self.q))
        lam[self.tri] = vp[:-1]
        s2 = float(vp[-1]) ** 2
        A, b, logdet, keep = np.zeros((self.p, self.p)), np.zeros(self.p), 0.0, []
        for XtX, XtZ, ZtZ, Xty, Zty, yty, n in self.blocks:
            M = np.eye(self.q) + lam.T @ ZtZ @ lam
            Mi = np.linalg.inv(M)
            xzl, zly = XtZ @ lam, lam.T @ Zty
            A += (XtX - xzl @ Mi @ xzl.T) / s2
            b += (Xty - xzl @ Mi @ zly) / s2
            logdet += n * math.log(s2) + np.linalg.slogdet(M)[1]
            keep.append((XtX, xzl, Mi, zly, Xty, yty))
        return A, b, logdet, keep, s2

    def deviance(self, vp):
        A, b, logdet, keep, s2 = self._parts(vp)
        C = np.linalg.inv(A)
        beta = C @ b
        rss = 0.0
        for XtX, xzl, Mi, zly, Xty, yty in keep:
            zr = zly - xzl.T @ beta
            rss += (yty - 2 * beta @ Xty + beta @ XtX @ beta - zr @ Mi @ zr) / s2
        return float(logdet + np.linalg.slogdet(A)[1] + rss)

    def vcov_beta(self, vp):
        return np.linalg.inv(self._parts(vp)[0])


def _num_hessian(f, x, h):
    k = len(x)
    H, f0 = np.zeros((k, k)), f(x)
    for i in range(k):
        ei = np.zeros(k)
        ei[i] = h[i]
        H[i, i] = (-f(x + 2 * ei) + 16 * f(x + ei) - 30 * f0 + 16 * f(x - ei) - f(x - 2 * ei)) / (12 * h[i] ** 2)
        for j in range(i + 1, k):
            ej = np.zeros(k)
            ej[j] = h[j]
            H[i, j] = H[j, i] = (f(x + ei + ej) - f(x + ei - ej) - f(x - ei + ej) + f(x - ei - ej)) / (4 * h[i] * h[j])
    return H


def _num_jacobian(f, x, h):
    out = []
    for i in range(len(x)):
        e = np.zeros(len(x))
        e[i] = h[i]
        out.append((-f(x + 2 * e) + 8 * f(x + e) - 8 * f(x - e) + f(x - 2 * e)) / (12 * h[i]))
    return out


def satterthwaite(fit, contrasts=None):
    """Satterthwaite degrees of freedom for contrasts of the fixed effects of a statsmodels MixedLM REML fit, computed
    as lmerTest does: df = 2 v^2 / (g' A g) with v = l' C(theta) l the contrast's variance, g its gradient in the
    variance parameters theta (numerical) and A = 2 H^-1 the asymptotic covariance of theta from the Hessian H of the
    REML deviance. statsmodels' estimates are first polished by Newton steps on the REML deviance. contrasts: a list of
    vectors (default: one per fixed effect). Multi-row contrasts (a matrix) give the F-test denominator df (lmerTest's
    contestMD). Returns a list of df (float, or None where it cannot be computed). Raises StatsError when the model is
    not supported or the Hessian is not positive definite (a variance on its boundary)."""
    C, J, A, p = _satterthwaite_parts(fit)
    out = []
    for L in (contrasts if contrasts is not None else list(np.eye(p))):
        out.append(_contrast_df(C, J, A, L))
    return out


def _satterthwaite_parts(fit):
    """(C, J, A, p) for satterthwaite(): the fixed effects' covariance at the polished REML estimates, its derivatives
    in the variance parameters, the asymptotic covariance of those parameters, and the number of fixed effects."""
    R = _Reml(fit)
    vp = R.start.copy()

    def step_of(x):
        return 1e-3 * np.maximum(np.abs(x), 0.1)
    try:
        dev = R.deviance(vp)
        for _ in range(6):
            h = step_of(vp)
            g = np.asarray(_num_jacobian(R.deviance, vp, h))
            H = _num_hessian(R.deviance, vp, h)
            new = vp - np.linalg.solve(H, g)
            d2 = R.deviance(new)
            if not d2 < dev:
                break
            done = dev - d2 < 1e-9
            vp, dev = new, d2
            if done:
                break
        h = step_of(vp)
        H = _num_hessian(R.deviance, vp, h)
        ev = np.linalg.eigvalsh(H)
        if not np.all(np.isfinite(ev)) or ev.min() <= 1e-10 * max(1.0, float(np.abs(ev).max())):
            raise StatsError("the REML Hessian is not positive definite (a variance is estimated on its boundary)")
        A = 2 * np.linalg.inv(H)
        C = R.vcov_beta(vp)
        J = _num_jacobian(R.vcov_beta, vp, h)
    except (np.linalg.LinAlgError, ValueError, OverflowError) as e:
        raise StatsError(f"Satterthwaite degrees of freedom could not be computed: {e}") from None
    return C, J, A, R.p


def _contrast_df(C, J, A, L):
    """Satterthwaite df of one contrast (a vector) or the F-test denominator df of several (a matrix, contestMD)."""
    def one(lv):
        v = float(lv @ C @ lv)
        gr = np.array([lv @ Jk @ lv for Jk in J])
        den = float(gr @ A @ gr)
        df = 2 * v * v / den if den > 0 else float("inf")
        return df if math.isfinite(df) and df > 0 else None
    L = np.atleast_2d(np.asarray(L, float))
    if L.shape[0] == 1:
        return one(L[0])
    w, P = np.linalg.eigh(L @ C @ L.T)          # contestMD: one df per eigen-direction, then combined
    nus = [one(row) for row in P.T @ L]
    if any(x is None for x in nus):
        return None
    E = sum(x / (x - 2) for x in nus if x > 2)
    return 2 * E / (E - L.shape[0]) if E > L.shape[0] else None


def contrast_df(fit_result, contrast):
    """The Satterthwaite df of a contrast of the fixed effects (vector in the order of fit_result["cov_fe"]["names"])
    from a mixed_model() result, or None when they could not be computed (the caller falls back). A result fitted
    with df_method="kenward_roger" gives the Kenward-Roger df instead."""
    krp = (fit_result or {}).get("kr_parts")
    if krp:
        from . import stats_kr
        return stats_kr.kr_df(stats_kr.from_plain(krp), contrast)
    parts = (fit_result or {}).get("df_parts")
    if not parts:
        return None
    try:
        return _contrast_df(np.asarray(parts["C"], float), [np.asarray(j, float) for j in parts["J"]],
                            np.asarray(parts["A"], float), contrast)
    except (ValueError, np.linalg.LinAlgError):
        return None


DF_METHODS = ("satterthwaite", "kenward_roger", "between_within")


def t_reference(fit, re_formula=None, alpha=0.05, df_method="satterthwaite"):
    """df_method: satterthwaite (default, below), kenward_roger (stats_kr: the Kenward-Roger adjusted standard errors
    and degrees of freedom as pbkrtest, falling back to Satterthwaite where they cannot be computed), or
    between_within (the conservative count only).

    p-values and CIs of a statsmodels MixedLM fit's fixed effects against a t distribution with Satterthwaite
    degrees of freedom (satterthwaite(), as lmerTest; checked against lmerTest's published values), falling back per
    term to between-within degrees of freedom, a conservative stand-in, when Satterthwaite cannot be computed (a
    variance on its boundary, an unsupported model); the large-sample Wald z results are kept as p_z, ci_low_z,
    ci_high_z. Between-within: a term is between-subject when its column is constant within every subject;
    between-subject terms, and within-subject terms that involve a variable with a random slope (re_formula), get
    df = subjects - between-subject parameters (intercept included); the other within-subject terms get the residual
    within-subject df = observations - subjects - within-subject parameters.
    Returns {terms: {name: {coef, se, ci_low, ci_high, p, df, df_method, z, p_z, ci_low_z, ci_high_z}}, df_between,
    df_within, df_method, inference}."""
    m = fit.model
    names = [str(x) for x in m.exog_names]
    exog = np.asarray(m.exog, float)
    rows = [np.asarray(r) for r in getattr(m, "row_indices", {}).values() if len(r)]
    n_subj, n_obs = len(rows), exog.shape[0]
    between = [all(np.ptp(exog[r, j]) == 0 for r in rows) for j in range(len(names))]
    revars = set(re.findall(r"[A-Za-z_]\w*", re_formula or ""))

    def slope(nm):
        return any(f.split("[")[0] in revars for f in nm.split(":"))
    p_b = int(sum(between))
    df_b = max(1, n_subj - p_b)
    df_w = max(1, n_obs - n_subj - (len(names) - p_b))
    if df_method not in DF_METHODS:
        raise StatsError(f"df_method must be one of {DF_METHODS}")
    parts, why, kr, why_kr = None, None, None, None
    if df_method == "kenward_roger":
        from . import stats_kr
        try:
            kr = stats_kr.kr_parts(fit)
            kr_df = [stats_kr.kr_df(kr, lv) for lv in np.eye(len(names))]
        except (StatsError, ValueError, np.linalg.LinAlgError) as e:
            kr, why_kr = None, str(e)
    if df_method == "between_within":
        sat, why = [None] * len(names), "between-within degrees of freedom were asked for"
    else:
        try:
            C, J, A, _ = _satterthwaite_parts(fit)
            sat = [_contrast_df(C, J, A, lv) for lv in np.eye(len(names))]
            parts = {"C": C.tolist(), "J": [j.tolist() for j in J], "A": A.tolist()}
        except StatsError as e:
            sat, why = [None] * len(names), str(e)
    q = 1 - alpha / 2
    zq = sps.norm.ppf(q)
    out = {}
    fe, bse = fit.fe_params, fit.bse_fe
    for j, nm in enumerate(names):
        coef, se = float(fe.iloc[j]), float(bse.iloc[j])
        se_z = se
        if kr is not None and kr_df[j] is not None:
            coef, se = float(kr["beta"][j]), float(math.sqrt(max(kr["PhiA"][j, j], 0.0)))
            se_z = float(math.sqrt(max(kr["Phi"][j, j], 0.0)))
            df, how = float(kr_df[j]), "Kenward-Roger"
        elif sat[j] is not None:
            df, how = float(sat[j]), "Satterthwaite"
        else:
            df, how = float(df_b if between[j] or slope(nm) else df_w), "between-within"
        z = coef / se_z if se_z > 0 else float("nan")
        t = coef / se if se > 0 else float("nan")
        if math.isfinite(z) and math.isfinite(t):
            p_t, p_z = float(2 * sps.t.sf(abs(t), df)), float(2 * sps.norm.sf(abs(z)))
        elif se == 0 and math.isfinite(coef):     # an exact fit: no sampling error
            p_t = p_z = 0.0 if coef != 0 else 1.0
        else:
            p_t = p_z = float("nan")
        tq = sps.t.ppf(q, df)
        out[nm] = {"coef": coef, "se": se, "ci_low": coef - tq * se, "ci_high": coef + tq * se, "p": p_t,
                   "df": df, "df_method": how, "z": z, "p_z": p_z, "ci_low_z": coef - zq * se_z,
                   "ci_high_z": coef + zq * se_z}
        if how == "Kenward-Roger":
            out[nm]["se_unadjusted"] = se_z
    methods = {v["df_method"] for v in out.values()}
    if methods == {"Kenward-Roger"}:
        from .stats_kr import T_INFERENCE_KR
        method, inference = "Kenward-Roger", T_INFERENCE_KR
    elif methods == {"Satterthwaite"}:
        method, inference = "Satterthwaite", T_INFERENCE_SATT
    elif methods == {"between-within"}:
        method = "between-within"
        if df_method == "between_within":
            inference = T_INFERENCE_BW + " (asked for)"
        else:
            inference = T_INFERENCE_BW + (f" (Satterthwaite degrees of freedom could not be computed: {why})"
                                          if why else "")
    else:
        method = "mixed"
        inference = (T_INFERENCE_SATT + "; terms where Satterthwaite could not be computed use between-within "
                     "degrees of freedom (df_method per term)")
    if why_kr:
        inference += f" (Kenward-Roger was asked for but could not be computed: {why_kr})"
    out_d = {"terms": out, "df_between": int(df_b), "df_within": int(df_w), "df_method": method,
             "inference": inference, "df_parts": parts}
    if kr is not None:
        from .stats_kr import to_plain
        out_d["kr_parts"] = to_plain(kr)
    return out_d


# ------------------------------------------------------------------ transforms decided on scale grounds
TRANSFORMS = ("none", "log", "log2", "log10", "logit")
_BASE = {"log": math.e, "log2": 2.0, "log10": 10.0, "logit": math.e}


def transform_values(values, transform):
    """(transformed {sample: value}, info) for a transform decided on scale grounds: log, log2, log10 for
    concentrations, ratios and fold changes (values must be > 0); logit for fractions or percentages (detected from
    the values: all within 0-1 are fractions, otherwise within 0-100 are percentages; 0 and 100% are refused).
    Raises StatsError with a sentence saying why when the values cannot be transformed."""
    if transform not in TRANSFORMS:
        raise StatsError(f"transform must be one of {TRANSFORMS}")
    vals = {k: float(v) for k, v in values.items()}
    if transform == "none":
        return vals, None
    if transform.startswith("log") and transform != "logit":
        bad = {k: v for k, v in vals.items() if not v > 0}
        if bad:
            raise StatsError(f"a {transform} transform needs values above 0, and {len(bad)} are not "
                             f"({dict(list(bad.items())[:5])}). Test on the raw scale with a rank-based design, or "
                             "fix the values first (a zero may be a value below the detection limit: see censored).")
        f = {"log": np.log, "log2": np.log2, "log10": np.log10}[transform]
        info = {"transform": transform, "base": _BASE[transform], "scale": None, "effect": "ratio",
                "sentence": f"tested on the {transform} scale; differences are reported back-transformed as ratios "
                            "(of geometric means for the means)"}
        return {k: float(f(v)) for k, v in vals.items()}, info
    # logit
    v = np.array(list(vals.values()), float)
    if len(v) and v.min() >= 0 and v.max() <= 1:
        scale, div = "fraction", 1.0
    elif len(v) and v.min() >= 0 and v.max() <= 100:
        scale, div = "percent", 100.0
    else:
        raise StatsError("a logit transform needs fractions (0-1) or percentages (0-100); these values range from "
                         f"{v.min():g} to {v.max():g}.")
    edge = {k: x for k, x in vals.items() if x <= 0 or x >= div}
    if edge:
        raise StatsError(f"a logit transform is undefined at 0 and {'1' if div == 1 else '100%'}, and {len(edge)} "
                         f"values are there ({dict(list(edge.items())[:5])}). Use a rank-based design, or a binomial "
                         "model on the counts.")
    info = {"transform": "logit", "base": math.e, "scale": scale, "effect": "odds ratio",
            "sentence": f"values read as {'fractions (all between 0 and 1)' if scale == 'fraction' else 'percentages'}"
                        "; tested on the logit scale; differences are reported back-transformed as odds ratios"}
    out = {}
    for k, x in vals.items():
        f_ = x / div
        out[k] = float(math.log(f_ / (1 - f_)))
    return out, info


def back_transform_mean(m, info):
    """A mean on the transformed scale back on the original one (a geometric mean for logs)."""
    if m is None or info is None:
        return m
    if info["transform"] == "logit":
        e = 1 / (1 + math.exp(-m))
        return e * (100.0 if info["scale"] == "percent" else 1.0)
    return float(info["base"] ** m)


def _back_effects(res, info):
    """Ratios (odds ratios for logit) with CIs next to every difference on the transformed scale."""
    b = info["base"]

    def r(x):
        return None if x is None or not math.isfinite(x) else float(b ** x)
    eff = res.get("effect") or {}
    if "difference" in eff:
        eff.update(ratio=r(eff["difference"]), ratio_ci_low=r(eff.get("ci_low")), ratio_ci_high=r(eff.get("ci_high")))
    elif eff and all(isinstance(v, dict) for v in eff.values()):        # mixed-model terms
        for v in eff.values():
            v.update(ratio=r(v.get("coef")), ratio_ci_low=r(v.get("ci_low")), ratio_ci_high=r(v.get("ci_high")))
    for pr in res.get("pairwise") or []:
        pr.update(ratio=r(pr.get("difference")), ratio_ci_low=r(pr.get("ci_low")), ratio_ci_high=r(pr.get("ci_high")))


def compare(values: dict, groups: dict, design="two_group", subjects: dict | None = None, order=None,
            transform="none", df_method=None):
    """values: {sample: number}; groups: {sample: group}; subjects: {sample: subject}.

    Returns (result dict, findings). order: group names, the first is the reference. transform: none, log, log2,
    log10 or logit (see transform_values): the test runs on the transformed values; means, medians and differences
    in the result are on that scale, raw_means and back_means (geometric means for logs) are on the original one,
    and every difference also gets a back-transformed ratio (odds ratio for logit) with its CI. df_method (design
    repeated only): the mixed model's degrees of freedom, satterthwaite (default), kenward_roger or between_within.
    """
    if df_method and design != "repeated":
        raise StatsError("df_method applies to design='repeated' (the mixed model) only")
    if not transform or transform == "none":
        return _compare_core(values, groups, design, subjects, order, df_method)
    use = {k: v for k, v in values.items() if k in groups and v is not None and np.isfinite(v)}
    tv, info = transform_values(use, transform)
    res, found = _compare_core({**values, **tv}, groups, design, subjects, order, df_method)
    res["transform"] = info
    res["raw_means"] = {g: (float(np.mean([use[k] for k in use if groups[k] == g]))
                            if any(groups[k] == g for k in use) else None) for g in res["groups"]}
    res["back_means"] = {g: back_transform_mean(m, info) for g, m in res["means"].items()}
    if res.get("tested"):
        _back_effects(res, info)
    return res, found


# ------------------------------------------------------------------ values outside the quantifiable range
CENSOR_METHODS = ("exclude", "rank", "half_lloq", "tobit")
RANK_OF = {"two_group": "two_group_rank", "multi_group": "multi_group_rank", "paired": "paired_rank",
           "two_group_rank": "two_group_rank", "multi_group_rank": "multi_group_rank", "paired_rank": "paired_rank"}


def default_censor_method(design):
    """rank for every design with a rank-based counterpart; the mixed model (repeated) has none, so exclude."""
    return "rank" if design in RANK_OF else "exclude"


def compare_censored(values, censored, groups, design="two_group", subjects=None, order=None, transform="none",
                     method=None, df_method=None):
    """compare() when some samples are outside the quantifiable range.

    values: {sample: number} of the quantified samples; censored: {sample: {"side": "below" | "above",
    "limit": the sample's LLOQ or ULOQ (dilution applied) or None}}. method:
      exclude   - leave them out (biases means away from the limit); a warn finding says how many per group.
      rank      - the rank-based design, censored values tied below (or above) every measured value.
      half_lloq - LLOQ/2 for values below the range and the ULOQ for values above it, with a sensitivity result at
                  0 (skipped for log and logit) and at the LLOQ.
      tobit     - a censored normal (Tobit) model of the group differences (compare_tobit), with the rank-based
                  result as its sensitivity check.
    Returns (result, findings) with result["censored"] describing what was done.
    """
    method = method or default_censor_method(design)
    if method not in CENSOR_METHODS:
        raise StatsError(f"censored must be one of {CENSOR_METHODS}")
    cens = {k: c for k, c in (censored or {}).items() if k in groups}
    if not cens:
        return compare(values, groups, design, subjects, order, transform, df_method)
    if df_method and method not in ("exclude", "half_lloq"):
        raise StatsError("df_method applies to the mixed model (design='repeated' with censored='exclude' or "
                         "'half_lloq'), not to censored='" + method + "'")
    findings = []
    per = {}
    for k, c in cens.items():
        d = per.setdefault(str(groups[k]), {"below": 0, "above": 0})
        d[c["side"]] += 1
    summary = {"method": method, "per_group": per, "samples": {k: c["side"] for k, c in cens.items()}}
    if method == "exclude":
        res, found = compare(values, groups, design, subjects, order, transform, df_method)
        txt = "; ".join(f"{g}: {d['below']} below and {d['above']} above" if d["above"] else f"{g}: {d['below']} below"
                        for g, d in per.items())
        findings.append(Finding(
            "stats.censored_excluded", "warn",
            f"{len(cens)} samples outside the quantifiable range were left out of the test ({txt} the range). "
            "Leaving out values below the LLOQ biases group means up (and values above the ULOQ, down). Use "
            "censored='rank' (rank-based test with them tied at the bottom or top) or 'half_lloq' (LLOQ/2 with a "
            "sensitivity check), or say why leaving them out is right.",
            sorted(cens), {"per_group": per}))
        res["censored"] = summary
        res["values_used"] = {k: v for k, v in values.items() if k in groups}
        return res, found + findings
    if method == "tobit":
        if design in ("paired", "repeated"):        # a random intercept per subject (stats_tobit_re)
            from .stats_tobit_re import compare_tobit_re
            res, found = compare_tobit_re(values, cens, groups, subjects, design, order, transform)
        else:
            res, found = compare_tobit(values, cens, groups, design, order, transform)
        cm = res.pop("censored_model", {})
        summary.update(design=design, **cm, note="Tobit model: censored samples enter the likelihood as 'at or below "
                       "the LLOQ' ('at or above the ULOQ'); means are the model's estimates of the group means")
        values_used = {k: v for k, v in values.items() if k in groups}
        values_used.update({k: c["limit"] for k, c in cens.items()})
        if res.get("tested"):
            try:                     # the rank-based result, the check that needs no normal model
                r2, _ = compare_censored(values, cens, groups, design,
                                         subjects if design in PAIRED_DESIGNS else None, order, transform, "rank")
                if r2.get("tested"):
                    res["sensitivity"] = {"rank_test": r2["test"] + " (censored values tied at the extremes)",
                                          "rank_p": r2["p"], "rank_min_p": r2.get("min_attainable_p")}
            except (StatsError, ValueError, ArithmeticError):
                pass
        res["censored"] = summary
        res["values_used"] = values_used
        return res, found + [_censored_note(cens, per, "modelled as censored at their limits (Tobit model, "
                                            "likelihood-ratio test)")]
    obs = np.array([v for k, v in values.items() if k in groups and v is not None and np.isfinite(v)], float)
    if method == "rank":
        if design not in RANK_OF:
            raise StatsError("censored='rank' needs a design with a rank-based counterpart; the mixed model (repeated) "
                             "has none: use censored='half_lloq' or 'exclude'")
        rdesign = RANK_OF[design]
        lo_l = [c["limit"] for c in cens.values() if c["side"] == "below" and c.get("limit") is not None]
        hi_l = [c["limit"] for c in cens.values() if c["side"] == "above" and c.get("limit") is not None]
        lo_ref = min(list(obs) + lo_l) if len(obs) or lo_l else 1.0
        hi_ref = max(list(obs) + hi_l) if len(obs) or hi_l else 1.0
        spread = float(np.ptp(obs)) if len(obs) > 1 else abs(lo_ref) or 1.0
        lo = lo_ref / 2 if lo_ref > 0 else lo_ref - spread
        hi = hi_ref * 2 if hi_ref > 0 else hi_ref + spread
        if transform == "logit":        # keep the substitutes inside (0, 1) or (0, 100)
            top = 100.0 if (len(obs) and obs.max() > 1) else 1.0
            hi = (hi_ref + top) / 2 if hi >= top else hi
        sub = {k: (lo if c["side"] == "below" else hi) for k, c in cens.items()}
        crossed = [k for k, c in cens.items() if c.get("limit") is not None and len(obs) and
                   (c["side"] == "below" and c["limit"] > obs.min() or c["side"] == "above" and c["limit"] < obs.max())]
        res, found = compare({**values, **sub}, groups, rdesign, subjects, order, transform)
        res["design_requested"] = design
        # means of groups with substituted values are not estimates; medians only while fewer than half are censored
        for g in res["groups"]:
            d = per.get(str(g))
            if d and (d["below"] or d["above"]):
                res["means"][g] = None
                if res.get("back_means"):
                    res["back_means"][g] = None
                if res.get("raw_means"):
                    res["raw_means"][g] = None
                n = res["n"].get(g, 0)
                if d["below"] * 2 >= n or d["above"] * 2 >= n:
                    res["medians"][g] = None
        summary.update(design=rdesign, note="censored values tied below (above) every measured value; the "
                       "Hodges-Lehmann estimate and median differences that involve them are approximate")
        if crossed:
            summary["limits_overlap"] = sorted(crossed)
            summary["note"] += ("; the limits of " + ", ".join(sorted(crossed)[:5]) + " overlap measured values "
                                "(different dilutions), so ranking them at the extreme is an assumption")
        res["censored"] = summary
        res["values_used"] = {k: v for k, v in {**values, **sub}.items() if k in groups}
        return res, found + [_censored_note(cens, per, f"tested with {DESIGN_TESTS[rdesign]}, these samples tied "
                                            "below (or above) every measured value")]
    # half_lloq
    nolim = sorted(k for k, c in cens.items() if c.get("limit") is None)
    if nolim:
        raise StatsError(f"censored='half_lloq' needs each censored sample's LLOQ or ULOQ, and none is stored for "
                         f"{nolim[:5]}; use censored='rank'")

    def sub_at(lowval):
        return {k: (lowval(c["limit"]) if c["side"] == "below" else c["limit"]) for k, c in cens.items()}
    half = {**values, **sub_at(lambda x: x / 2)}
    res, found = compare(half, groups, design, subjects, order, transform, df_method)
    res["values_used"] = {k: v for k, v in half.items() if k in groups}
    sens = {}
    for label, f in (("at_zero", lambda x: 0.0), ("at_lloq", lambda x: x)):
        if label == "at_zero" and transform not in (None, "none"):
            sens[label] = "skipped: 0 is undefined on the " + transform + " scale"
            continue
        try:
            r2, _ = compare({**values, **sub_at(f)}, groups, design, subjects, order, transform, df_method)
        except StatsError as e:
            sens[label] = f"not computed: {e}"
            continue
        sens[label] = r2.get("p") if r2.get("tested") else None
    summary.update(design=design, substituted="LLOQ/2 below the range, the ULOQ above it",
                   sensitivity={f"p_{k}": v for k, v in sens.items()})
    res["censored"] = summary
    return res, found + [_censored_note(cens, per, "LLOQ/2 substituted below the range and the ULOQ above it, with "
                                        "the test repeated at 0 and at the LLOQ (stats/<name>/censored/...)")]


def _censored_note(cens, per, how):
    txt = "; ".join(f"{g}: {d['below'] + d['above']}" for g, d in per.items())
    return Finding("stats.censored_values", "info",
                   f"{len(cens)} samples were outside the quantifiable range ({txt}): {how}.", sorted(cens),
                   {"per_group": per})


# ------------------------------------------------------------------ Tobit: censored normal regression
TOBIT_DESIGNS = ("two_group", "multi_group")
TOBIT_TEST = "Tobit model (censored normal regression), likelihood-ratio test (small-sample F reference)"
TOBIT_SMALL_N = 6       # fewer measured (uncensored) values than this in a group: a warning (see compare_tobit)


def _tobit_negll(par, y, status, X, hessian=False):
    """Negative log-likelihood of a censored normal regression, its gradient and (hessian=True) its Hessian, in
    (coef, log sigma). Each value contributes g(z) (minus log sigma when measured), z = (y - x b) / sigma."""
    from scipy.special import log_ndtr
    k = X.shape[1]
    b, ls = par[:k], par[k]
    s = math.exp(ls)
    z = (y - X @ b) / s
    ll, g1, g2 = np.empty_like(z), np.empty_like(z), np.empty_like(z)     # g(z), g'(z), g''(z)
    o, lo, hi = status == 0, status < 0, status > 0
    ll[o] = -ls - 0.5 * z[o] ** 2 - 0.5 * math.log(2 * math.pi)
    g1[o], g2[o] = -z[o], -1.0
    ll[lo] = log_ndtr(z[lo])
    lam = np.exp(sps.norm.logpdf(z[lo]) - ll[lo])                        # phi / Phi
    g1[lo], g2[lo] = lam, -lam * (z[lo] + lam)
    ll[hi] = log_ndtr(-z[hi])
    h = np.exp(sps.norm.logpdf(z[hi]) - ll[hi])                          # phi / (1 - Phi)
    g1[hi], g2[hi] = -h, -h * (h - z[hi])
    gb = -(X.T @ g1) / s                                                 # dz/db = -x / sigma
    gs = -float(g1 @ z) - float(o.sum())                                 # dz/dlog sigma = -z
    if not hessian:
        return -float(ll.sum()), -np.r_[gb, gs]
    H = np.empty((k + 1, k + 1))
    H[:k, :k] = (X.T * g2) @ X / s ** 2
    H[:k, k] = H[k, :k] = X.T @ (g1 + z * g2) / s
    H[k, k] = float(z @ g1 + (z ** 2) @ g2)
    return -float(ll.sum()), -np.r_[gb, gs], -H


def tobit_fit(y, status, X):
    """Maximum-likelihood fit of a Tobit (censored normal) regression y = X b + e, e ~ N(0, sigma^2), as in R's
    AER::tobit / survreg(dist="gaussian"). status per value: 0 measured, -1 left-censored (the true value is at or
    below y, e.g. y = the LLOQ), +1 right-censored (at or above y, e.g. the ULOQ). Newton-Raphson with step halving
    from least squares (BFGS first if that fails). Returns {coef, se, cov (of coef and log sigma, from the observed
    information), sigma, log_sigma, log_sigma_se, loglik, converged}; checked against AER::tobit's published fits."""
    from scipy.optimize import minimize
    y, status, X = np.asarray(y, float), np.asarray(status, int), np.asarray(X, float)
    k = X.shape[1]
    b0 = np.linalg.lstsq(X, y, rcond=None)[0]
    s0 = float(np.std(y - X @ b0)) or float(np.std(y)) or 1.0

    def newton(par, iters=100):
        for _ in range(iters):
            val, g, H = _tobit_negll(par, y, status, X, True)
            try:
                step = np.linalg.solve(H, g)
                if not g @ step > 0:            # not a descent direction: fall back to the gradient
                    step = g / max(1.0, float(np.abs(g).max()))
            except np.linalg.LinAlgError:
                step = g / max(1.0, float(np.abs(g).max()))
            t = 1.0
            while t > 1e-8 and not _tobit_negll(par - t * step, y, status, X)[0] <= val:
                t /= 2
            if t <= 1e-8:
                break
            par = par - t * step
            if float(np.max(np.abs(t * step))) < 1e-11:
                break
        return par
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        par = newton(np.r_[b0, math.log(s0)])
        val, g, H = _tobit_negll(par, y, status, X, True)
        if not (np.all(np.isfinite(g)) and float(np.max(np.abs(g))) < 1e-6 * max(1.0, abs(val))):
            opt = minimize(lambda p: _tobit_negll(p, y, status, X), np.r_[b0, math.log(s0)], jac=True,
                           method="BFGS", options={"gtol": 1e-9, "maxiter": 1000})
            par = newton(opt.x)
            val, g, H = _tobit_negll(par, y, status, X, True)
    try:
        cov = np.linalg.inv(H)
        ok = bool(np.all(np.isfinite(cov)) and np.all(np.diag(cov) > 0))
    except np.linalg.LinAlgError:
        cov, ok = np.full((k + 1, k + 1), np.nan), False
    conv = ok and bool(np.all(np.isfinite(g))) and float(np.max(np.abs(g))) < 1e-4 * max(1.0, abs(val))
    se = np.sqrt(np.diag(cov)) if ok else np.full(k + 1, np.nan)
    return {"coef": par[:k], "se": se[:k], "cov": cov, "sigma": math.exp(par[k]), "log_sigma": float(par[k]),
            "log_sigma_se": float(se[k]), "loglik": -val, "converged": bool(conv)}


def compare_tobit(values, censored, groups, design="two_group", order=None, transform="none"):
    """Group differences from a Tobit model when some samples are outside the quantifiable range: values below the
    LLOQ are left-censored at their LLOQ, values above the ULOQ right-censored at their ULOQ (dilution applied), all
    on the scale of the test (log limits for a log transform). One common SD. Every censored sample needs its limit.

    The p-value is the likelihood-ratio test of the groups read against an F distribution, F = (exp(LR/N) - 1) (N - k)
    / q on q = k - 1 and N - k df (N samples, k groups), and the differences have Wald 95% CIs with the covariance
    scaled by N / (N - k) and a t(N - k) quantile. Without censoring both are exactly the ANOVA F-test and the t
    intervals; the plain chi-square LR p and z intervals (as AER::tobit prints) are kept as p_chisq, ci_low_z,
    ci_high_z. In simulation (eval/stats_validation/tobit_sim.py: two normal groups, 0-50% censored, 4-40 per group)
    the chi-square p rejected a true null in 5-11% of data sets and the z intervals covered 85-95%; the F reference
    rejected 4.0-5.9% from 8 per group on (2-6% below that, conservative under heavy censoring) and the t intervals
    covered 94-98%. Returns (result, findings) in compare()'s layout, with result["censored_model"] holding the
    model details."""
    if design not in TOBIT_DESIGNS:
        raise StatsError(f"censored='tobit' models independent groups (design two_group or multi_group) and paired or "
                         f"repeated designs (a random intercept per subject), not {design}; for rank-based designs use "
                         "censored='rank'")
    nolim = sorted(k for k, c in censored.items() if c.get("limit") is None)
    if nolim:
        raise StatsError(f"censored='tobit' needs each censored sample's LLOQ or ULOQ, and none is stored for "
                         f"{nolim[:5]}; use censored='rank'")
    findings = []
    missing = [k for k in list(values) + list(censored) if k not in groups]
    if missing:
        findings.append(Finding("stats.samples_without_group", "warn",
                                f"{missing} have values but no group; they were left out.", missing))
    raw = {k: float(v) for k, v in values.items() if k in groups and v is not None and np.isfinite(v)}
    lim = {k: float(c["limit"]) for k, c in censored.items() if k in groups}
    side = {k: c["side"] for k, c in censored.items() if k in groups}
    info = None
    if transform and transform != "none":
        tv, info = transform_values({**raw, **lim}, transform)
        tv = dict(tv)
    else:
        tv = {**raw, **lim}
    samples = list(raw) + [k for k in lim if k not in raw]
    levels = list(order) if order else sorted({groups[k] for k in samples})
    if len(levels) < 2:
        raise StatsError(f"need at least 2 groups, found {levels}")
    if design == "two_group" and len(levels) != 2:
        raise StatsError(f"two_group needs exactly 2 groups, found {levels}")
    samples = [k for k in samples if groups[k] in levels]
    n = {g: sum(1 for k in samples if groups[k] == g) for g in levels}
    per = {}
    for k in lim:
        d = per.setdefault(str(groups[k]), {"below": 0, "above": 0})
        d[side[k]] += 1
    res = {"design": design, "groups": levels, "n": n, "means": {g: None for g in levels},
           "sds": {g: None for g in levels}, "medians": {}}
    for g in levels:
        v = sorted(tv[k] if k in raw else (-math.inf if side[k] == "below" else math.inf)
                   for k in samples if groups[k] == g)
        res["medians"][g] = float(np.median(v)) if v and math.isfinite(float(np.median(v))) else None
    small = [g for g, k in n.items() if k < MIN_REPLICATES]
    if small:
        findings.append(Finding(
            "stats.too_few_replicates", "block",
            f"groups {small} have fewer than {MIN_REPLICATES} independent samples ({n}); no test was run. "
            "Report the per-sample values descriptively.", [], {"n": n}))
        res["tested"] = False
        return res, findings
    measured = {g: sum(1 for k in samples if groups[k] == g and k in raw) for g in levels}
    none = [g for g in levels if measured[g] == 0]
    if none:
        raise StatsError(f"every sample of {none} is outside the quantifiable range, so a Tobit model has no "
                         "estimate for that group (its mean runs to the limit); use censored='rank' and report how "
                         "many samples were below the LLOQ per group")
    y = np.array([tv[k] for k in samples], float)
    status = np.array([0 if k in raw else (-1 if side[k] == "below" else 1) for k in samples], int)
    gi = np.array([levels.index(groups[k]) for k in samples])
    X = np.zeros((len(samples), len(levels)))
    X[:, 0] = 1.0
    for j in range(1, len(levels)):
        X[gi == j, j] = 1.0
    full = tobit_fit(y, status, X)
    null = tobit_fit(y, status, X[:, :1])
    if not (full["converged"] and null["converged"]):
        raise StatsError("the Tobit model did not converge (often when almost every value in a group is censored); "
                         "use censored='rank'")
    lr = max(0.0, 2 * (full["loglik"] - null["loglik"]))
    dfm, N = len(levels) - 1, len(samples)
    df2 = N - len(levels)
    p_chisq = float(sps.chi2.sf(lr, dfm))
    if df2 >= 1:
        fstat = math.expm1(min(lr / N, 700.0)) * df2 / dfm
        p = float(sps.f.sf(fstat, dfm, df2))
        tq, scale = float(sps.t.ppf(0.975, df2)), N / df2
    else:
        fstat, p, tq, scale = None, p_chisq, float(sps.norm.ppf(0.975)), 1.0
    b, cov = full["coef"], full["cov"][:len(levels), :len(levels)]
    zq = float(sps.norm.ppf(0.975))
    for j, g in enumerate(levels):
        res["means"][g] = float(b[0] + (b[j] if j else 0.0))
        res["sds"][g] = float(full["sigma"])

    def contrast(i, j):
        L = np.zeros(len(levels))
        if j:
            L[j] += 1
        if i:
            L[i] -= 1
        d = float(L @ b)
        se_z = float(math.sqrt(max(L @ cov @ L, 0.0)))
        se = se_z * math.sqrt(scale)
        pw = float(2 * sps.t.sf(abs(d / se), df2)) if se > 0 and df2 >= 1 else \
            float(2 * sps.norm.sf(abs(d / se))) if se > 0 else float("nan")
        return {"difference": d, "se": se, "ci_low": d - tq * se, "ci_high": d + tq * se, "p": pw,
                "ci_low_z": d - zq * se_z, "ci_high_z": d + zq * se_z}
    res.update(test=TOBIT_TEST, statistic=float(fstat if fstat is not None else lr), p=p, df=dfm, df2=df2,
               p_chisq=p_chisq, lr_statistic=float(lr))
    if design == "two_group":
        c = contrast(0, 1)
        res["effect"] = {**{k: v for k, v in c.items() if k != "p"}, "p_wald": c["p"],
                         "estimate": "Tobit difference of means", "contrast": f"{levels[1]} - {levels[0]}"}
    else:
        pairs = []
        for i in range(len(levels)):
            for j in range(i + 1, len(levels)):
                pairs.append({"contrast": f"{levels[j]} - {levels[i]}", **contrast(i, j)})
        for pr, pa in zip(pairs, p_adjust([pr["p"] for pr in pairs], "holm")):
            pr["p_adj"] = float(pa)
        res["effect"] = {"lr_statistic": float(lr)}
        res["pairwise"] = pairs
    res["normality"] = {}
    res["tested"] = True
    if info:
        res["transform"] = info
        res["raw_means"] = {g: (float(np.mean([raw[k] for k in samples if groups[k] == g and k in raw]))
                                if not per.get(str(g)) else None) for g in levels}
        res["back_means"] = {g: back_transform_mean(m, info) for g, m in res["means"].items()}
        _back_effects(res, info)
    n_cens = int((status != 0).sum())
    res["censored_model"] = {"sigma": float(full["sigma"]), "loglik": float(full["loglik"]),
                             "loglik_null": float(null["loglik"]), "lr_statistic": float(lr), "lr_df": dfm,
                             "f_df2": df2, "p_chisq": p_chisq, "n_censored": n_cens, "n_measured": measured}
    thin = {g: m for g, m in measured.items() if m < TOBIT_SMALL_N}
    heavy = {g: k - measured[g] for g, k in n.items() if (k - measured[g]) * 2 > k}
    if thin or heavy:
        why = []
        if thin:
            why.append("few measured values (" + ", ".join(f"{g}: {m}" for g, m in thin.items()) + ")")
        if heavy:
            why.append("more than half of a group censored (" + ", ".join(f"{g}: {c} of {n[g]}"
                                                                         for g, c in heavy.items()) + ")")
        findings.append(Finding(
            "stats.tobit_small_n", "warn",
            f"The Tobit model rests on {' and '.join(why)}. The model then leans on its normal shape below the "
            "LLOQ, which the data cannot check, and its p-value and CIs are approximate. Report the rank-based "
            "result (stats/<name>/sensitivity/rank_p) next to it and do not rest a claim on one of them alone.",
            [], {"n_measured": measured, "n_censored": n_cens}))
    return res, findings


# ------------------------------------------------------------------ the test chosen from the labeled design (§3.3)
DESIGN_TESTS = {"two_group": "Welch's t-test", "multi_group": "one-way ANOVA with Tukey's test",
                "paired": "paired t-test", "repeated": "linear mixed model",
                "two_group_rank": "Mann-Whitney U test", "paired_rank": "Wilcoxon signed-rank test",
                "multi_group_rank": "Kruskal-Wallis test with Dunn's test"}
CONTROL_ROLES = ("none", "unstained", "FMO", "isotype", "blank", "standard")


def choose_design(labels, override=None):
    """The statistical test for the labeled samples, with one plain sentence saying why.

    labels: {sample: {"group": .., "pair": .. (optional subject/pair id), "control": .., "replicate": ..}}.
    Samples with a control role other than "none" (unstained, FMO, isotype, blank, standard) and technical
    replicates are left out of the groups. Returns {design, test, groups, n, sentence, overridden}; design is None
    when there is nothing to compare.
    """
    use = {s: lb for s, lb in (labels or {}).items()
           if (lb or {}).get("group") and (lb.get("control") or "none") in ("none", "")
           and (lb.get("replicate") or "biological") != "technical"}
    groups = sorted({str(lb["group"]) for lb in use.values()})
    n = {g: sum(1 for lb in use.values() if str(lb["group"]) == g) for g in groups}
    pairs = {}
    for lb in use.values():
        if lb.get("pair"):
            pairs.setdefault(str(lb["pair"]), []).append(str(lb["group"]))
    paired = len(groups) == 2 and len(pairs) >= 2 and all(sorted(v) == groups for v in pairs.values())
    chosen = override if override in DESIGN_TESTS else None
    if len(groups) < 2:
        return {"design": None, "test": None, "groups": groups, "n": n, "overridden": False,
                "sentence": ("No groups are labeled, so there is nothing to compare: label each sample's group "
                             "or condition and a test is chosen for you." if not groups else
                             f"Only one group ({groups[0]}) is labeled, so there is nothing to compare it with.")}
    design = chosen or ("paired" if paired else "two_group" if len(groups) == 2 else "multi_group")
    if chosen:
        sentence = f"You chose the {DESIGN_TESTS[design]}."
        if design in PAIRED_DESIGNS and not paired:
            sentence += " Label which samples are pairs (the Pair column), or it cannot run."
        if design in ("two_group", "paired", "two_group_rank", "paired_rank") and len(groups) != 2:
            sentence += f" It compares two groups, and {len(groups)} are labeled."
    else:
        sentence = {
            "two_group": f"Two groups ({groups[0]} and {groups[1]}) of independent samples, so Welch's t-test, which "
                         "does not assume the two groups vary equally.",
            "multi_group": f"{len(groups)} groups ({', '.join(groups)}), so a one-way ANOVA, then Tukey's test to "
                           "compare each pair without inflating false positives.",
            "paired": f"Each sample in {groups[0]} is paired with one in {groups[1]} (same subject), so a paired "
                      "t-test, which compares the differences within each pair.",
        }[design]
    small = [g for g, k in n.items() if k < MIN_REPLICATES]
    if small:
        sentence += (f" {', '.join(small)} {'has' if len(small) == 1 else 'have'} fewer than {MIN_REPLICATES} "
                     "samples, so no p-value will be computed; the values are shown per sample.")
    return {"design": design, "test": DESIGN_TESTS[design], "groups": groups, "n": n,
            "overridden": bool(chosen), "sentence": sentence}


# ------------------------------------------------------------------ survival / tumour growth: mixed models (begin)
def mixed_model(df, formula, group_col, re_formula=None, df_method="satterthwaite"):
    """A linear mixed model with the repeated design's machinery (statsmodels MixedLM, REML), for any fixed-effects
    formula: e.g. tumour log volume ~ group * day with a random intercept (re_formula None) or a random intercept and
    slope per animal (re_formula "~day"). Returns {terms: {term: {coef, se, ci_low, ci_high, p}}, cov_fe {names,
    matrix} (the fixed effects' covariance, for contrasts), converged, n_obs, n_groups, random, re_formula, warnings,
    notes}; raises StatsError when the model cannot be fitted. converged trusts statsmodels' own flag (a first
    optimiser that fails and an L-BFGS retry that converges is a note) and a positive-definite covariance."""
    import warnings

    import statsmodels.formula.api as smf
    caught = []
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        try:
            fit = smf.mixedlm(formula, df, groups=df[group_col], re_formula=re_formula).fit(reml=True)
        except (ValueError, np.linalg.LinAlgError) as e:
            raise StatsError(f"the mixed model could not be fitted: {e}") from None
        caught = [str(x.message) for x in w]
    tref = t_reference(fit, re_formula, df_method=df_method)
    terms = {str(t): tref["terms"][str(t)] for t in fit.fe_params.index}
    converged, bad, notes = _mixed_fit_health(fit, caught)
    fe = [str(t) for t in fit.fe_params.index]
    try:
        cov_fe = np.asarray(fit.cov_params().loc[fit.fe_params.index, fit.fe_params.index], float).tolist()
    except (ValueError, KeyError, np.linalg.LinAlgError):
        cov_fe = None
    if tref.get("kr_parts"):            # Kenward-Roger: contrasts use the adjusted covariance
        cov_fe = tref["kr_parts"]["PhiA"]
    return {"terms": terms, "cov_fe": {"names": fe, "matrix": cov_fe}, "converged": converged, "n_obs": int(fit.nobs),
            "n_groups": int(len(fit.random_effects)),
            "random": "intercept" if not re_formula else f"intercept + {re_formula.lstrip('~').strip()}",
            "re_formula": re_formula, "warnings": bad[:3], "notes": notes[:4], "inference": tref["inference"],
            "df_between": tref["df_between"], "df_within": tref["df_within"], "df_method": tref["df_method"],
            "df_parts": tref["df_parts"], **({"kr_parts": tref["kr_parts"]} if tref.get("kr_parts") else {})}


def _mixed_fit_health(fit, caught):
    """(converged, problems, notes) of a statsmodels MixedLM fit from its own flag, its random-effects covariance and
    the warnings it raised. statsmodels warns "failed to converge" for its first optimiser and then "Retrying MixedLM
    optimization with lbfgs"; when the retry converges (fit.converged) those two are notes, not failures. "The MLE may
    be on the boundary" is raised even when every variance is estimated, so it is a note too. A Hessian or random-effects
    covariance that is not positive definite, a singular matrix, non-finite standard errors or fit.converged False
    make the fit unusable."""
    flag = bool(getattr(fit, "converged", True))
    retried = any("retrying" in m.lower() for m in caught)
    bad, notes = [], []
    for m in caught:
        lo = m.lower()
        if "converge" in lo or "retrying" in lo:
            (notes if flag else bad).append(m)
        elif "positive definite" in lo or "singular" in lo:
            bad.append(m)
        else:
            notes.append(m)
    try:
        cov = np.asarray(fit.cov_re, float)
        if cov.size:
            ev = np.linalg.eigvalsh(cov)
            if not np.all(np.isfinite(ev)):
                bad.append("the random-effects covariance is not finite")
            elif ev.min() <= 1e-12 * max(1.0, float(np.abs(ev).max())):
                if cov.shape[0] > 1:   # a slope variance or correlation on its boundary: the structure is too rich
                    bad.append("the random-effects covariance is not positive definite (a variance or correlation "
                               "is estimated on its boundary)")
                else:                  # a zero between-group variance is a valid fit (it reduces to least squares)
                    notes.append("the between-group variance is estimated as zero")
    except (ValueError, np.linalg.LinAlgError, TypeError):
        pass
    try:
        if not np.all(np.isfinite(np.asarray(fit.bse_fe, float))):
            bad.append("some fixed-effect standard errors are not finite")
    except (ValueError, TypeError):
        pass
    if flag and retried and not bad:
        notes.insert(0, "the first optimiser did not converge; statsmodels retried with L-BFGS and that fit converged")
    return flag and not bad, bad, notes


# ------------------------------------------------------------------ survival / tumour growth: mixed models (end)
