"""A random-intercept Tobit model for censored values in paired and repeated designs.

y_ij = x_ij b + u_i + e_ij with u_i ~ N(0, sigma_u^2) per subject and e_ij ~ N(0, sigma_e^2); values below the LLOQ
are left-censored at their LLOQ, values above the ULOQ right-censored at their ULOQ. The likelihood integrates u_i
out by Gauss-Hermite quadrature, as R's censReg does for panel data (checked against censReg's saved test output,
tests/test_stats_tobit_re.py). The fit is by maximum likelihood (BFGS on the analytic gradient, then Newton steps);
standard errors come from the observed information.

compare_tobit_re() tests the groups with the likelihood-ratio statistic read as F = (exp(LR/m) - 1) df2 / q on q and
df2 = m - q degrees of freedom, m = observations minus subjects (the within-subject observations). Without censoring,
with complete data and a between-subject variance inside its range, this is exactly the paired t-test (two groups)
or the repeated-measures ANOVA F (several); the Wald intervals scale the covariance by m / df2 and use a t(df2)
quantile, which is then exactly the paired t interval. Type-I error and coverage under censoring were checked by
simulation (eval/stats_validation/tobit_re_sim.py).
"""

import math

import numpy as np
from scipy import stats as sps
from scipy.special import log_ndtr

from .findings import Finding
from .stats import (MIN_REPLICATES, StatsError, TOBIT_SMALL_N, _back_effects, back_transform_mean, p_adjust,
                    tobit_fit, transform_values)

TOBIT_RE_DESIGNS = ("paired", "repeated")
TOBIT_RE_TEST = ("Tobit model with a random intercept per subject (censored normal mixed model), likelihood-ratio "
                 "test (small-sample F reference)")
N_QUAD = 40              # plain Gauss-Hermite points; doubled (up to MAX_QUAD) until the log-likelihood is stable
N_QUAD_ADAPTIVE = 12     # adaptive Gauss-Hermite points (the default), doubled the same way
MAX_QUAD = 160


def _negll(par, y, status, X, M, a, logw, grad=True):
    """Negative log-likelihood (and gradient) of the random-intercept Tobit model. par = (b, log sigma_u, log
    sigma_e); M: subjects x observations indicator; a, logw: Gauss-Hermite nodes and log weights / sqrt(pi)."""
    k = X.shape[1]
    b, lsu, lse = par[:k], par[k], par[k + 1]
    lsu, lse = min(max(lsu, -40.0), 40.0), min(max(lse, -40.0), 40.0)       # keep a wild line search finite
    su, se = math.exp(lsu), math.exp(lse)
    shift = math.sqrt(2.0) * su * a                                      # u at each node
    z = ((y - X @ b)[:, None] - shift[None, :]) / se                     # N x H
    o, lo, hi = status == 0, status < 0, status > 0
    g = np.empty_like(z)
    g[o] = -lse - 0.5 * z[o] ** 2 - 0.5 * math.log(2 * math.pi)
    g[lo] = log_ndtr(z[lo])
    g[hi] = log_ndtr(-z[hi])
    S = M @ g + logw[None, :]                                            # subjects x H
    mx = S.max(axis=1, keepdims=True)
    li = (mx[:, 0] + np.log(np.exp(S - mx).sum(axis=1)))
    nll = -float(li.sum())
    if not grad:
        return nll
    pi = np.exp(S - li[:, None])                                         # posterior weight of each node
    g1 = np.empty_like(z)
    g1[o] = -z[o]
    g1[lo] = np.exp(sps.norm.logpdf(z[lo]) - g[lo])
    g1[hi] = -np.exp(sps.norm.logpdf(z[hi]) - g[hi])
    W = M.T @ pi                                                         # N x H: the weights of each obs' subject
    R = W * g1
    gb = -(X.T @ R.sum(axis=1)) / se
    gsu = float(np.sum(R * (-shift[None, :] / se)))
    gse = float(np.sum(W * g1 * (-z))) - float(o.sum())
    return nll, -np.r_[gb, gsu, gse]


def _g_parts(z, o, lo, hi, lse, second=False):
    """log density / log probability g(z) of each value given u, and dg/dz (and d2g/dz2)."""
    g = np.empty_like(z)
    g[o] = -lse - 0.5 * z[o] ** 2 - 0.5 * math.log(2 * math.pi)
    g[lo] = log_ndtr(z[lo])
    g[hi] = log_ndtr(-z[hi])
    g1 = np.empty_like(z)
    g1[o] = -z[o]
    g1[lo] = np.exp(sps.norm.logpdf(z[lo]) - g[lo])
    g1[hi] = -np.exp(sps.norm.logpdf(z[hi]) - g[hi])
    if not second:
        return g, g1
    g2 = np.empty_like(z)
    g2[o] = -1.0
    g2[lo] = -g1[lo] * (z[lo] + g1[lo])
    g2[hi] = -g1[hi] * (z[hi] + g1[hi])
    return g, g1, g2


def _modes(par, y, status, X, sid, n_s):
    """Per subject, the mode of the integrand in u and its curvature SD (for adaptive quadrature)."""
    k = X.shape[1]
    lsu, lse = min(max(par[k], -40.0), 40.0), min(max(par[k + 1], -40.0), 40.0)
    su, se = math.exp(lsu), math.exp(lse)
    r = y - X @ par[:k]
    o, lo, hi = status == 0, status < 0, status > 0
    u = np.zeros(n_s)
    for _ in range(100):
        z = (r - u[sid]) / se
        _, g1, g2 = _g_parts(z, o, lo, hi, lse, True)
        d1 = -np.bincount(sid, g1, n_s) / se - u / su ** 2
        d2 = np.bincount(sid, g2, n_s) / se ** 2 - 1 / su ** 2
        step = d1 / d2
        u = u - step
        if float(np.max(np.abs(step))) < 1e-10 * max(1.0, su):
            break
    z = (r - u[sid]) / se
    _, _, g2 = _g_parts(z, o, lo, hi, lse, True)
    d2 = np.bincount(sid, g2, n_s) / se ** 2 - 1 / su ** 2
    return u, 1.0 / np.sqrt(-d2)


def _negll_adapt(par, y, status, X, sid, n_s, nodes, lognode_w, grad=True):
    """Negative log-likelihood (and gradient) with adaptive Gauss-Hermite quadrature at fixed per-subject nodes
    (nodes: subjects x H values of u; lognode_w: log of the matching weights, Jacobian included)."""
    k = X.shape[1]
    lsu, lse = par[k], par[k + 1]
    lsu, lse = min(max(lsu, -40.0), 40.0), min(max(lse, -40.0), 40.0)       # keep a wild line search finite
    su, se = math.exp(lsu), math.exp(lse)
    U = nodes[sid]                                                       # N x H
    z = ((y - X @ par[:k])[:, None] - U) / se
    o, lo, hi = status == 0, status < 0, status > 0
    g, g1 = _g_parts(z, o, lo, hi, lse)
    S = np.zeros((n_s, nodes.shape[1]))
    np.add.at(S, sid, g)
    S += lognode_w - lsu - 0.5 * math.log(2 * math.pi) - nodes ** 2 / (2 * su ** 2)
    mx = S.max(axis=1, keepdims=True)
    li = mx[:, 0] + np.log(np.exp(S - mx).sum(axis=1))
    nll = -float(li.sum())
    if not grad:
        return nll
    pi = np.exp(S - li[:, None])
    W = pi[sid]
    gb = -(X.T @ (W * g1).sum(axis=1)) / se
    gsu = float(np.sum(pi * (-1.0 + nodes ** 2 / su ** 2)))
    gse = float(np.sum(W * g1 * (-z))) - float(o.sum())
    return nll, -np.r_[gb, gsu, gse]


def _hessian(f, x):
    k = len(x)
    H = np.zeros((k, k))
    for i in range(k):
        h = 1e-5 * max(1.0, abs(x[i]))
        e = np.zeros(k)
        e[i] = h
        H[i] = (f(x + e)[1] - f(x - e)[1]) / (2 * h)
    return (H + H.T) / 2


def _minimise(f, x0):
    from scipy.optimize import minimize
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        opt = minimize(f, x0, jac=True, method="BFGS", options={"gtol": 1e-9, "maxiter": 2000})
        par = opt.x
        for _ in range(20):                       # Newton steps on the numerical Hessian of the gradient
            val, g = f(par)
            H = _hessian(f, par)
            try:
                step = np.linalg.solve(H, g)
            except np.linalg.LinAlgError:
                break
            t = 1.0
            while t > 1e-6 and not f(par - t * step)[0] <= val + 1e-12:
                t /= 2
            if t <= 1e-6:
                break
            par = par - t * step
            if float(np.max(np.abs(t * step))) < 1e-10:
                break
        val, g = f(par)
        H = _hessian(f, par)
    return par, val, g, H


def tobit_re_fit(y, status, X, subject, n_quad=None, start=None, adaptive=True):
    """Maximum-likelihood fit of the random-intercept Tobit model. status per value: 0 measured, -1 left-censored at
    y, +1 right-censored at y; subject: one label per value. adaptive (default): adaptive Gauss-Hermite quadrature,
    the nodes of each subject centred at the mode of its integrand and scaled by its curvature, re-centred until the
    estimates settle; adaptive=False: plain Gauss-Hermite quadrature as censReg (its default is 8 points). n_quad:
    fixed number of points (None: N_QUAD, doubled until the log-likelihood changes by less than 1e-4). Returns
    {coef, se, cov (coef, log sigma_u, log sigma_e), sigma_u, sigma_e, loglik, converged, n_quad, boundary
    (sigma_u estimated at about zero)}."""
    y, status, X = np.asarray(y, float), np.asarray(status, int), np.asarray(X, float)
    labs = {s: i for i, s in enumerate(dict.fromkeys(subject))}
    sid = np.array([labs[s] for s in subject], int)
    n_s = len(labs)
    M = np.zeros((n_s, len(y)))
    M[sid, np.arange(len(y))] = 1.0
    k = X.shape[1]
    if start is None:
        t0 = tobit_fit(y, status, X)
        s0 = max(float(t0["sigma"]), 1e-6) if math.isfinite(t0["sigma"]) else float(np.std(y)) or 1.0
        b0 = np.asarray(t0["coef"], float) if np.all(np.isfinite(t0["coef"])) else np.linalg.lstsq(X, y, rcond=None)[0]
        start = np.r_[b0, math.log(s0 / math.sqrt(2)), math.log(s0 / math.sqrt(2))]

    def objective(nq, par):
        """f(params) at nq points; adaptive: nodes centred at the modes for `par`."""
        a, w = np.polynomial.hermite.hermgauss(nq)
        if not adaptive:
            logw = np.log(w) - 0.5 * math.log(math.pi)
            return lambda p: _negll(p, y, status, X, M, a, logw)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            c, sd = _modes(par, y, status, X, sid, n_s)
        nodes = c[:, None] + math.sqrt(2.0) * sd[:, None] * a[None, :]
        lw = np.log(w)[None, :] + a[None, :] ** 2 + np.log(math.sqrt(2.0) * sd)[:, None]
        return lambda p: _negll_adapt(p, y, status, X, sid, n_s, nodes, lw)

    def at_boundary(par):
        return par[k] - par[k + 1] < math.log(1e-3)

    def fit_at(nq, x0):
        par = np.asarray(x0, float)
        for _ in range(1 if not adaptive else 30):
            f = objective(nq, par)
            new, val, g, H = _minimise(f, par)
            moved = float(np.max(np.abs(new - par)))
            par = new
            if moved < 1e-7 or at_boundary(par):
                break
        if adaptive and not at_boundary(par):       # value, gradient and Hessian with nodes centred at the estimate
            f = objective(nq, par)
            with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
                val, g = f(par)
                H = _hessian(f, par)
        return par, val, g, H

    nq = n_quad or (N_QUAD if not adaptive else N_QUAD_ADAPTIVE)
    par, val, g, H = fit_at(nq, start)
    if n_quad is None:
        while not at_boundary(par) and abs(objective(2 * nq, par)(par)[0] - val) >= 1e-4:
            if 2 * nq > MAX_QUAD:
                raise StatsError("the random-intercept Tobit likelihood could not be integrated accurately")
            nq *= 2
            par, val, g, H = fit_at(nq, par)
    if at_boundary(par):
        # the between-subject variance is estimated as zero: the model is the independent Tobit model (its limit)
        t = tobit_fit(y, status, X)
        cov = np.full((k + 2, k + 2), np.nan)
        idx = list(range(k)) + [k + 1]
        cov[np.ix_(idx, idx)] = t["cov"]
        return {"coef": np.asarray(t["coef"]), "se": np.asarray(t["se"]), "cov": cov, "sigma_u": 0.0,
                "sigma_e": float(t["sigma"]), "log_sigma_u": float("-inf"), "log_sigma_e": float(t["log_sigma"]),
                "loglik": float(t["loglik"]), "converged": bool(t["converged"]), "n_quad": nq, "boundary": True,
                "par": np.r_[t["coef"], -np.inf, t["log_sigma"]], "adaptive": bool(adaptive)}
    try:
        cov = np.linalg.inv(H)
        ok = bool(np.all(np.isfinite(cov)) and np.all(np.diag(cov) > 0))
    except np.linalg.LinAlgError:
        cov, ok = np.full((k + 2, k + 2), np.nan), False
    conv = ok and bool(np.all(np.isfinite(g))) and float(np.max(np.abs(g))) < 1e-4 * max(1.0, abs(val))
    se = np.sqrt(np.diag(cov)) if ok else np.full(k + 2, np.nan)
    return {"coef": par[:k], "se": se[:k], "cov": cov, "sigma_u": math.exp(par[k]), "sigma_e": math.exp(par[k + 1]),
            "log_sigma_u": float(par[k]), "log_sigma_e": float(par[k + 1]), "loglik": -val, "converged": bool(conv),
            "n_quad": nq, "boundary": False, "par": par, "adaptive": bool(adaptive)}


def compare_tobit_re(values, censored, groups, subjects, design="paired", order=None, transform="none"):
    """Group differences in a paired or repeated design when some samples are outside the quantifiable range, from a
    random-intercept Tobit model (see the module docstring). Returns (result, findings) in compare()'s layout: two
    groups give effect {difference, ci_low, ci_high, ...}, more give pairwise contrasts with Holm-adjusted p.
    result["censored_model"] holds the model details."""
    if design not in TOBIT_RE_DESIGNS:
        raise StatsError(f"the random-intercept Tobit model is for designs {TOBIT_RE_DESIGNS}, not {design}")
    nolim = sorted(k for k, c in censored.items() if c.get("limit") is None)
    if nolim:
        raise StatsError(f"censored='tobit' needs each censored sample's LLOQ or ULOQ, and none is stored for "
                         f"{nolim[:5]}; use censored='rank'")
    findings = []
    raw = {k: float(v) for k, v in values.items() if k in groups and v is not None and np.isfinite(v)}
    lim = {k: float(c["limit"]) for k, c in censored.items() if k in groups}
    side = {k: c["side"] for k, c in censored.items() if k in groups}
    nosub = sorted(k for k in list(raw) + list(lim) if (subjects or {}).get(k) in (None, ""))
    if nosub:
        raise StatsError(f"censored='tobit' with design '{design}' needs a subject for every sample; none for "
                         f"{nosub[:5]}")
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
    if design == "paired" and len(levels) != 2:
        raise StatsError(f"paired needs exactly 2 groups, found {levels}")
    samples = [k for k in samples if groups[k] in levels]
    dup = {}
    for k in samples:
        dup.setdefault((subjects[k], groups[k]), []).append(k)
    twice = [v for v in dup.values() if len(v) > 1]
    if design == "paired" and twice:
        raise StatsError(f"paired needs one sample per subject and group; {twice[0]} share a subject and group")
    n = {g: sum(1 for k in samples if groups[k] == g) for g in levels}
    n_subj = {g: len({subjects[k] for k in samples if groups[k] == g}) for g in levels}
    per = {}
    for k in lim:
        d = per.setdefault(str(groups[k]), {"below": 0, "above": 0})
        d[side[k]] += 1
    res = {"design": design, "groups": levels, "n": n, "n_subjects": {str(g): v for g, v in n_subj.items()},
           "means": {g: None for g in levels}, "sds": {g: None for g in levels}, "medians": {}}
    for g in levels:
        v = sorted(tv[k] if k in raw else (-math.inf if side[k] == "below" else math.inf)
                   for k in samples if groups[k] == g)
        res["medians"][g] = float(np.median(v)) if v and math.isfinite(float(np.median(v))) else None
    if design == "paired":
        by = {}
        for k in samples:
            by.setdefault(subjects[k], set()).add(groups[k])
        res["n_pairs"] = sum(1 for s in by.values() if len(s) == 2)
    small = [g for g, k in n_subj.items() if k < MIN_REPLICATES]
    if small or (design == "paired" and res["n_pairs"] < MIN_REPLICATES):
        findings.append(Finding(
            "stats.too_few_replicates", "block",
            f"fewer than {MIN_REPLICATES} subjects in a group ({n_subj}); no test was run. Report the per-sample "
            "values descriptively.", [], {"n_subjects": n_subj}))
        res["tested"] = False
        return res, findings
    measured = {g: sum(1 for k in samples if groups[k] == g and k in raw) for g in levels}
    none = [g for g in levels if measured[g] == 0]
    if none:
        raise StatsError(f"every sample of {none} is outside the quantifiable range, so a Tobit model has no "
                         "estimate for that group (its mean runs to the limit); use censored='rank' (paired) and "
                         "report how many samples were below the LLOQ per group")
    y = np.array([tv[k] for k in samples], float)
    status = np.array([0 if k in raw else (-1 if side[k] == "below" else 1) for k in samples], int)
    subj = [subjects[k] for k in samples]
    gi = np.array([levels.index(groups[k]) for k in samples])
    X = np.zeros((len(samples), len(levels)))
    X[:, 0] = 1.0
    for j in range(1, len(levels)):
        X[gi == j, j] = 1.0
    try:
        full = tobit_re_fit(y, status, X, subj)
        null = tobit_re_fit(y, status, X[:, :1], subj)
    except (OverflowError, FloatingPointError, ValueError, np.linalg.LinAlgError):
        full = null = {"converged": False}
    if not (full["converged"] and null["converged"]):
        raise StatsError("the random-intercept Tobit model did not converge (often when almost every value in a "
                         "group is censored); use censored='rank' (paired) or report the values descriptively")
    lr = max(0.0, 2 * (full["loglik"] - null["loglik"]))
    q, N, S = len(levels) - 1, len(samples), len(set(subj))
    m = N - S
    df2 = m - q
    p_chisq = float(sps.chi2.sf(lr, q))
    if df2 >= 1:
        fstat = math.expm1(min(lr / m, 700.0)) * df2 / q
        p = float(sps.f.sf(fstat, q, df2))
        tq, scale = float(sps.t.ppf(0.975, df2)), m / df2
    else:
        fstat, p, tq, scale = None, p_chisq, float(sps.norm.ppf(0.975)), 1.0
    b, cov = full["coef"], full["cov"][:len(levels), :len(levels)]
    zq = float(sps.norm.ppf(0.975))
    for j, g in enumerate(levels):
        res["means"][g] = float(b[0] + (b[j] if j else 0.0))
        res["sds"][g] = float(math.hypot(full["sigma_u"], full["sigma_e"]))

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
    res.update(test=TOBIT_RE_TEST, statistic=float(fstat if fstat is not None else lr), p=p, df=q, df2=df2,
               p_chisq=p_chisq, lr_statistic=float(lr))
    if len(levels) == 2:
        c = contrast(0, 1)
        res["effect"] = {**{k: v for k, v in c.items() if k != "p"}, "p_wald": c["p"],
                         "estimate": "Tobit (random intercept) difference of means",
                         "contrast": f"{levels[1]} - {levels[0]}"}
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
        res["back_means"] = {g: back_transform_mean(mv, info) for g, mv in res["means"].items()}
        _back_effects(res, info)
    n_cens = int((status != 0).sum())
    res["censored_model"] = {"sigma": float(full["sigma_e"]), "sigma_subject": float(full["sigma_u"]),
                             "loglik": float(full["loglik"]), "loglik_null": float(null["loglik"]),
                             "lr_statistic": float(lr), "lr_df": q, "f_df2": df2, "p_chisq": p_chisq,
                             "n_censored": n_cens, "n_measured": measured, "n_subjects": S,
                             "quadrature_points": full["n_quad"]}
    thin = {g: mv for g, mv in measured.items() if mv < TOBIT_SMALL_N}
    heavy = {g: k - measured[g] for g, k in n.items() if (k - measured[g]) * 2 > k}
    if thin or heavy:
        why = []
        if thin:
            why.append("few measured values (" + ", ".join(f"{g}: {mv}" for g, mv in thin.items()) + ")")
        if heavy:
            why.append("more than half of a group censored (" + ", ".join(f"{g}: {c} of {n[g]}"
                                                                         for g, c in heavy.items()) + ")")
        findings.append(Finding(
            "stats.tobit_small_n", "warn",
            f"The Tobit model rests on {' and '.join(why)}. The model then leans on its normal shape below the "
            "LLOQ, which the data cannot check, and its p-value and CIs are approximate. Report the rank-based "
            "result (stats/<name>/sensitivity/rank_p, paired designs) or the per-subject values next to it and do "
            "not rest a claim on one of them alone.", [], {"n_measured": measured, "n_censored": n_cens}))
    if full["boundary"]:
        findings.append(Finding(
            "stats.tobit_no_subject_variance", "info",
            "The between-subject variance of the random-intercept Tobit model is estimated as zero, so the model "
            "treats the samples as independent; the F reference still counts only within-subject observations.",
            [], {}))
    return res, findings
