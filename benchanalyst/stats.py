"""Statistics with the test fixed by the design, not chosen after seeing the data.

| design       | test                                   | effect size and interval              |
| ------------ | -------------------------------------- | ------------------------------------- |
| two_group    | Welch t-test                           | difference of means, 95% CI; Hedges g |
| multi_group  | one-way ANOVA, then Tukey HSD          | eta squared; pairwise diffs with CIs  |
| paired       | paired t-test (pairs by subject)       | mean paired difference, 95% CI; d_z   |
| repeated     | linear mixed model, random intercept   | group coefficient, 95% CI             |
|              | per subject (statsmodels MixedLM)      |                                       |

The unit of replication is the sample the caller passes (an animal, a donor,
a well), never an event or a cell. Fewer than 3 replicates in a group is a
`block` finding: no p-value is computed.
"""

import math

import numpy as np
from scipy import stats as sps

from .findings import Finding

DESIGNS = ("two_group", "multi_group", "paired", "repeated")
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


def compare(values: dict, groups: dict, design="two_group", subjects: dict | None = None, order=None):
    """values: {sample: number}; groups: {sample: group}; subjects: {sample: subject}.

    Returns (result dict, findings). order: group names, the first is the reference.
    """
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
           "sds": {g: float(np.std(v, ddof=1)) if len(v) > 1 else None for g, v in data.items()}}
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
    elif design == "paired":
        if len(levels) != 2 or not subjects:
            raise StatsError("paired needs 2 groups and a subject for every sample")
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
        t = sps.ttest_rel(b, a)
        se = np.std(diff, ddof=1) / math.sqrt(len(diff))
        q = sps.t.ppf(0.975, len(diff) - 1)
        res.update(test="paired t-test", statistic=float(t.statistic), p=float(t.pvalue), n_pairs=len(pairs),
                   effect={"difference": float(diff.mean()), "ci_low": float(diff.mean() - q * se),
                           "ci_high": float(diff.mean() + q * se),
                           "d_z": float(diff.mean() / np.std(diff, ddof=1)) if np.std(diff, ddof=1) else float("nan"),
                           "contrast": f"{levels[1]} - {levels[0]}"})
    else:  # repeated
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
        ci = fit.conf_int()
        res.update(test="linear mixed model (random intercept per subject)",
                   effect={t: {"coef": float(fit.params[t]), "ci_low": float(ci.loc[t, 0]),
                               "ci_high": float(ci.loc[t, 1]), "p": float(fit.pvalues[t])} for t in terms},
                   p=float(min(fit.pvalues[t] for t in terms)) if terms else float("nan"))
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


# ------------------------------------------------------------------ the test chosen from the labeled design (§3.3)
DESIGN_TESTS = {"two_group": "Welch's t-test", "multi_group": "one-way ANOVA with Tukey's test",
                "paired": "paired t-test", "repeated": "linear mixed model"}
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
        if design == "paired" and not paired:
            sentence += " Label which samples are pairs (the Pair column), or it cannot run."
        if design in ("two_group", "paired") and len(groups) != 2:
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
    ci = fit.conf_int()
    terms = {}
    for t in fit.fe_params.index:
        terms[str(t)] = {"coef": float(fit.fe_params[t]), "se": float(fit.bse_fe[t]), "ci_low": float(ci.loc[t, 0]),
                         "ci_high": float(ci.loc[t, 1]), "p": float(fit.pvalues[t])}
    converged, bad, notes = _mixed_fit_health(fit, caught)
    fe = [str(t) for t in fit.fe_params.index]
    try:
        cov_fe = np.asarray(fit.cov_params().loc[fit.fe_params.index, fit.fe_params.index], float).tolist()
    except (ValueError, KeyError, np.linalg.LinAlgError):
        cov_fe = None
    return {"terms": terms, "cov_fe": {"names": fe, "matrix": cov_fe}, "converged": converged, "n_obs": int(fit.nobs),
            "n_groups": int(len(fit.random_effects)),
            "random": "intercept" if not re_formula else f"intercept + {re_formula.lstrip('~').strip()}",
            "re_formula": re_formula, "warnings": bad[:3], "notes": notes[:4]}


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
