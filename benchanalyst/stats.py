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
them at the extremes, substituting LLOQ/2 with a sensitivity check, or excluding them with a warning. Mixed models
(repeated, mixed_model) take p-values and CIs from a t reference with between-within degrees of freedom
(t_reference); the Wald z results are kept as p_z.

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


def _compare_core(values: dict, groups: dict, design="two_group", subjects: dict | None = None, order=None):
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
        tref = t_reference(fit)
        eff = {t: tref["terms"][t] for t in terms}
        res.update(test="linear mixed model (random intercept per subject)", effect=eff,
                   p=float(min(eff[t]["p"] for t in terms)) if terms else float("nan"),
                   p_z=float(min(eff[t]["p_z"] for t in terms)) if terms else float("nan"),
                   inference=tref["inference"], df_between=tref["df_between"])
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
T_INFERENCE = ("t reference with between-within degrees of freedom (between-subject terms, and terms with a random "
               "slope: subjects minus between-subject fixed effects; other within-subject terms: observations minus "
               "subjects minus within-subject fixed effects); the Wald z results are kept as p_z")


def t_reference(fit, re_formula=None, alpha=0.05):
    """p-values and CIs of a statsmodels MixedLM fit's fixed effects against a t distribution with between-within
    degrees of freedom, a conservative stand-in for Kenward-Roger or Satterthwaite (which statsmodels lacks); the
    large-sample Wald z results are kept as p_z, ci_low_z, ci_high_z. A term is between-subject when its column is
    constant within every subject. Between-subject terms, and within-subject terms that involve a variable with a
    random slope (re_formula), get df = subjects - between-subject parameters (intercept included); the other
    within-subject terms get the residual within-subject df = observations - subjects - within-subject parameters.
    Returns {terms: {name: {coef, se, ci_low, ci_high, p, df, z, p_z, ci_low_z, ci_high_z}}, df_between, df_within,
    inference}."""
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
    q = 1 - alpha / 2
    zq = sps.norm.ppf(q)
    out = {}
    fe, bse = fit.fe_params, fit.bse_fe
    for j, nm in enumerate(names):
        coef, se = float(fe.iloc[j]), float(bse.iloc[j])
        df = df_b if between[j] or slope(nm) else df_w
        z = coef / se if se > 0 else float("nan")
        if math.isfinite(z):
            p_t, p_z = float(2 * sps.t.sf(abs(z), df)), float(2 * sps.norm.sf(abs(z)))
        elif se == 0 and math.isfinite(coef):     # an exact fit: no sampling error
            p_t = p_z = 0.0 if coef != 0 else 1.0
        else:
            p_t = p_z = float("nan")
        tq = sps.t.ppf(q, df)
        out[nm] = {"coef": coef, "se": se, "ci_low": coef - tq * se, "ci_high": coef + tq * se, "p": p_t,
                   "df": int(df), "z": z, "p_z": p_z, "ci_low_z": coef - zq * se, "ci_high_z": coef + zq * se}
    return {"terms": out, "df_between": int(df_b), "df_within": int(df_w), "inference": T_INFERENCE}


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
            transform="none"):
    """values: {sample: number}; groups: {sample: group}; subjects: {sample: subject}.

    Returns (result dict, findings). order: group names, the first is the reference. transform: none, log, log2,
    log10 or logit (see transform_values): the test runs on the transformed values; means, medians and differences
    in the result are on that scale, raw_means and back_means (geometric means for logs) are on the original one,
    and every difference also gets a back-transformed ratio (odds ratio for logit) with its CI.
    """
    if not transform or transform == "none":
        return _compare_core(values, groups, design, subjects, order)
    use = {k: v for k, v in values.items() if k in groups and v is not None and np.isfinite(v)}
    tv, info = transform_values(use, transform)
    res, found = _compare_core({**values, **tv}, groups, design, subjects, order)
    res["transform"] = info
    res["raw_means"] = {g: (float(np.mean([use[k] for k in use if groups[k] == g]))
                            if any(groups[k] == g for k in use) else None) for g in res["groups"]}
    res["back_means"] = {g: back_transform_mean(m, info) for g, m in res["means"].items()}
    if res.get("tested"):
        _back_effects(res, info)
    return res, found


# ------------------------------------------------------------------ values outside the quantifiable range
CENSOR_METHODS = ("exclude", "rank", "half_lloq")
RANK_OF = {"two_group": "two_group_rank", "multi_group": "multi_group_rank", "paired": "paired_rank",
           "two_group_rank": "two_group_rank", "multi_group_rank": "multi_group_rank", "paired_rank": "paired_rank"}


def default_censor_method(design):
    """rank for every design with a rank-based counterpart; the mixed model (repeated) has none, so exclude."""
    return "rank" if design in RANK_OF else "exclude"


def compare_censored(values, censored, groups, design="two_group", subjects=None, order=None, transform="none",
                     method=None):
    """compare() when some samples are outside the quantifiable range.

    values: {sample: number} of the quantified samples; censored: {sample: {"side": "below" | "above",
    "limit": the sample's LLOQ or ULOQ (dilution applied) or None}}. method:
      exclude   - leave them out (biases means away from the limit); a warn finding says how many per group.
      rank      - the rank-based design, censored values tied below (or above) every measured value.
      half_lloq - LLOQ/2 for values below the range and the ULOQ for values above it, with a sensitivity result at
                  0 (skipped for log and logit) and at the LLOQ.
    Returns (result, findings) with result["censored"] describing what was done.
    """
    method = method or default_censor_method(design)
    if method not in CENSOR_METHODS:
        raise StatsError(f"censored must be one of {CENSOR_METHODS}")
    cens = {k: c for k, c in (censored or {}).items() if k in groups}
    if not cens:
        return compare(values, groups, design, subjects, order, transform)
    findings = []
    per = {}
    for k, c in cens.items():
        d = per.setdefault(str(groups[k]), {"below": 0, "above": 0})
        d[c["side"]] += 1
    summary = {"method": method, "per_group": per, "samples": {k: c["side"] for k, c in cens.items()}}
    if method == "exclude":
        res, found = compare(values, groups, design, subjects, order, transform)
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
    res, found = compare(half, groups, design, subjects, order, transform)
    res["values_used"] = {k: v for k, v in half.items() if k in groups}
    sens = {}
    for label, f in (("at_zero", lambda x: 0.0), ("at_lloq", lambda x: x)):
        if label == "at_zero" and transform not in (None, "none"):
            sens[label] = "skipped: 0 is undefined on the " + transform + " scale"
            continue
        try:
            r2, _ = compare({**values, **sub_at(f)}, groups, design, subjects, order, transform)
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
def mixed_model(df, formula, group_col, re_formula=None):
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
    tref = t_reference(fit, re_formula)
    terms = {str(t): tref["terms"][str(t)] for t in fit.fe_params.index}
    converged, bad, notes = _mixed_fit_health(fit, caught)
    fe = [str(t) for t in fit.fe_params.index]
    try:
        cov_fe = np.asarray(fit.cov_params().loc[fit.fe_params.index, fit.fe_params.index], float).tolist()
    except (ValueError, KeyError, np.linalg.LinAlgError):
        cov_fe = None
    return {"terms": terms, "cov_fe": {"names": fe, "matrix": cov_fe}, "converged": converged, "n_obs": int(fit.nobs),
            "n_groups": int(len(fit.random_effects)),
            "random": "intercept" if not re_formula else f"intercept + {re_formula.lstrip('~').strip()}",
            "re_formula": re_formula, "warnings": bad[:3], "notes": notes[:4], "inference": tref["inference"],
            "df_between": tref["df_between"], "df_within": tref["df_within"]}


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
