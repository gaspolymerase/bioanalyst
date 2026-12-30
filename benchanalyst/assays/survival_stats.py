"""Survival statistics: Kaplan-Meier with Greenwood CIs and medians, the log-rank test, Cox proportional hazards and
the proportional-hazards test on Schoenfeld residuals. No model is involved; numbers follow R's survival package.

statsmodels does the estimation where it can (SurvfuncRight for the Kaplan-Meier estimate and its Greenwood standard
error, survdiff for the log-rank statistic, PHReg for the Cox fit with Efron ties). What it lacks is written here and
checked against R's own printed output on its bundled data (tests/test_survival_reference.py,
eval/PUBLIC-VALIDATION.md section 6):

- pointwise CIs on the log scale (R's conf.type = "log", survfit's default): exp(log S +- z se(log S)), upper end
  capped at 1, where se(log S) is the square root of Greenwood's sum d / (n (n - d));
- the median and its CI as R's quantile.survfit finds them: the first time the curve is <= 0.5 (the midpoint of the
  flat stretch when the curve sits exactly at 0.5), and the times the upper and lower CI curves cross 0.5;
- numbers at risk and events at chosen times (summary.survfit's table);
- observed and expected events per group for the log-rank table (and the stratified test, summed over strata);
- the Cox model's global tests (likelihood ratio, Wald, score) and Harrell's concordance;
- cox.zph (survival >= 3.0): for each term, a score test of adding x * g(t) to the fitted model, at the fitted
  coefficients with the added ones at 0, using the full information matrix of both (Efron's tie handling); g is the
  time transform ('km': 1 - KM(t-), R's default; 'identity', 'log', 'rank'). The global test adds all terms at once.
  Scaled Schoenfeld residuals (beta + d Var(beta) r) are returned for plots;
- the reverse Kaplan-Meier median follow-up (Schemper & Smith 1996).
"""

import math
import warnings

import numpy as np
import pandas as pd
from scipy import stats as sps

TOL = math.sqrt(np.finfo(float).eps)        # R's sqrt(.Machine$double.eps), for "the curve is exactly 0.5"


# ------------------------------------------------------------------ Kaplan-Meier
def _clean(time, event):
    t = np.asarray(time, float)
    e = np.asarray(event, float)
    ok = np.isfinite(t) & np.isfinite(e)
    return t[ok], (e[ok] > 0).astype(int)


def km(time, event, conf=0.95):
    """The Kaplan-Meier curve at each distinct event time, with Greenwood standard errors and log-scale CIs.

    Returns {n, events, times, surv, se (of S), se_log, lower, upper, n_risk, n_event, z}. Times with no event are not
    rows (the curve does not change there); censoring times come from censor_times()."""
    from statsmodels.duration.survfunc import SurvfuncRight
    t, e = _clean(time, event)
    z = float(sps.norm.ppf(0.5 + conf / 2))
    out = {"n": int(len(t)), "events": int(e.sum()), "z": z, "conf": conf}
    if not len(t) or not e.any():
        out.update(times=np.array([]), surv=np.array([]), se=np.array([]), se_log=np.array([]),
                   lower=np.array([]), upper=np.array([]), n_risk=np.array([]), n_event=np.array([]))
        return out
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sf = SurvfuncRight(t, e)
        times = np.asarray(sf.surv_times, float)
        surv = np.asarray(sf.surv_prob, float)
        se = np.asarray(sf.surv_prob_se, float)
    n_risk = np.asarray(sf.n_risk, float)
    n_event = np.asarray(sf.n_events, float)
    # Greenwood on the log scale, written out (statsmodels gives se of S; S = 0 or n = d leaves it undefined)
    with np.errstate(divide="ignore", invalid="ignore"):
        gw = np.cumsum(np.where(n_risk > n_event, n_event / (n_risk * (n_risk - n_event)), np.inf))
        se_log = np.sqrt(gw)
        lower = np.where(surv > 0, np.exp(np.log(surv) - z * se_log), np.nan)
        upper = np.where(surv > 0, np.minimum(1.0, np.exp(np.log(surv) + z * se_log)), np.nan)
    lower[~np.isfinite(se_log)] = np.nan
    upper[~np.isfinite(se_log)] = np.nan
    out.update(times=times, surv=surv, se=se, se_log=se_log, lower=lower, upper=upper, n_risk=n_risk,
               n_event=n_event)
    return out


def censor_times(time, event):
    t, e = _clean(time, event)
    return np.sort(t[e == 0])


def _first_cross(x, y, p=0.5):
    """R quantile.survfit: the first x where y <= p; where y is exactly p over a stretch, the midpoint of the stretch
    (from where it reaches p to where it drops below). NaN when the curve never reaches p (or is undefined there)."""
    ok = np.isfinite(y)
    x, y = np.asarray(x, float)[ok], np.asarray(y, float)[ok]
    hit = np.flatnonzero(y <= p + TOL)
    if not len(hit):
        return float("nan")
    i1 = hit[0]
    if abs(y[i1] - p) < TOL:
        below = np.flatnonzero(y < p - TOL)
        if len(below):
            return float((x[i1] + x[below[0]]) / 2)
    return float(x[i1])


def km_quantile(curve, p=0.5):
    """(estimate, ci_low, ci_high) of the time at which survival falls to p (p = 0.5: the median). The lower CI curve
    reaches p first, so it gives the lower limit; the upper curve the upper limit (NaN when it never reaches p)."""
    x = curve["times"]
    if not len(x):
        return float("nan"), float("nan"), float("nan")
    return (_first_cross(x, curve["surv"], p), _first_cross(x, curve["lower"], p), _first_cross(x, curve["upper"], p))


def km_at(curve, time, event, at):
    """summary.survfit(times=at): rows {time, n_risk, n_event (since the previous time), surv, se, lower, upper}."""
    t, e = _clean(time, event)
    rows, prev = [], -np.inf
    x = curve["times"]
    for a in sorted(float(v) for v in at):
        k = np.searchsorted(x, a, side="right") - 1          # last event time <= a
        if k >= 0:
            s, se, lo, hi = (float(curve[c][k]) for c in ("surv", "se", "lower", "upper"))
        else:
            s, se, lo, hi = 1.0, 0.0, 1.0, 1.0
        rows.append({"time": a, "n_risk": int((t >= a).sum()), "n_event": int(((t > prev) & (t <= a) & (e == 1)).sum()),
                     "surv": s, "se": se, "lower": lo, "upper": hi})
        prev = a
    return rows


def risk_table(time, at):
    t = np.asarray(time, float)
    return [int((t >= a).sum()) for a in at]


def step_points(curve, time, event):
    """The curve as plot points: (0, 1), then each event time; and the censoring marks (time, S at that time)."""
    xs = np.r_[0.0, curve["times"]]
    ys = np.r_[1.0, curve["surv"]]
    lo = np.r_[1.0, curve["lower"]]
    hi = np.r_[1.0, curve["upper"]]
    marks = []
    for c in censor_times(time, event):
        k = np.searchsorted(curve["times"], c, side="right") - 1
        marks.append((float(c), float(curve["surv"][k]) if k >= 0 else 1.0))
    return xs, ys, lo, hi, marks


def reverse_km_median(time, event):
    """Median follow-up by the reverse Kaplan-Meier method (censoring treated as the event)."""
    t, e = _clean(time, event)
    if not len(t) or e.all():
        return float("nan")
    c = km(t, 1 - e)
    return _first_cross(c["times"], c["surv"]) if len(c["times"]) else float("nan")


def nice_ticks(tmax, n=6):
    """Round tick times from 0 to about tmax (for the numbers-at-risk table)."""
    if not np.isfinite(tmax) or tmax <= 0:
        return [0.0]
    raw = tmax / max(n - 1, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return [float(round(k * step, 10)) for k in range(int(math.floor(tmax / step + 1e-9)) + 1)]


# ------------------------------------------------------------------ restricted mean survival time
def rmst(time, event, tau, conf=0.95):
    """Restricted mean survival time up to tau: the area under the Kaplan-Meier curve from 0 to tau, with the
    Greenwood-type variance sum_j A_j^2 d_j / (n_j (n_j - d_j)), A_j the area from event time t_j to tau (as R's
    survRM2::rmst2; Royston & Parmar 2013). Returns {rmst, se, var, ci_low, ci_high, n, events, n_risk_tau}."""
    t, e = _clean(time, event)
    tau = float(tau)
    z = float(sps.norm.ppf(0.5 + conf / 2))
    c = km(t, e, conf)
    x = np.asarray(c["times"], float)
    keep = x <= tau
    x, s = x[keep], np.asarray(c["surv"], float)[keep]
    nr, d = np.asarray(c["n_risk"], float)[keep], np.asarray(c["n_event"], float)[keep]
    areas = np.diff(np.r_[0.0, x, tau]) * np.r_[1.0, s]
    est = float(areas.sum())
    with np.errstate(divide="ignore", invalid="ignore"):
        w = np.where(nr > d, d / (nr * (nr - d)), 0.0)
    after = np.cumsum(areas[::-1])[::-1][1:]          # A_j: area from t_j to tau
    var = float(np.sum(after ** 2 * w))
    se = math.sqrt(var)
    return {"rmst": est, "se": se, "var": var, "ci_low": est - z * se, "ci_high": est + z * se, "n": int(len(t)),
            "events": int(e.sum()), "events_by_tau": int(e[t <= tau].sum()), "n_risk_tau": int((t >= tau).sum()),
            "tau": tau}


def rmst_contrast(a, b, conf=0.95):
    """Group b against reference a: difference (b - a) and ratio (b / a) of RMST with normal-theory CIs (the ratio on
    the log scale) and two-sided z-test p-values, as survRM2. NaN when a standard error is 0 (no events)."""
    z = float(sps.norm.ppf(0.5 + conf / 2))
    diff = b["rmst"] - a["rmst"]
    se_d = math.sqrt(a["var"] + b["var"])
    out = {"diff": diff, "diff_se": se_d}
    if se_d > 0:
        out.update(diff_ci_low=diff - z * se_d, diff_ci_high=diff + z * se_d,
                   p=float(2 * sps.norm.sf(abs(diff / se_d))))
    else:
        out.update(diff_ci_low=float("nan"), diff_ci_high=float("nan"), p=float("nan"))
    if a["rmst"] > 0 and b["rmst"] > 0:
        lr = math.log(b["rmst"] / a["rmst"])
        se_r = math.sqrt(a["var"] / a["rmst"] ** 2 + b["var"] / b["rmst"] ** 2)
        out["ratio"] = math.exp(lr)
        if se_r > 0:
            out.update(ratio_ci_low=math.exp(lr - z * se_r), ratio_ci_high=math.exp(lr + z * se_r),
                       ratio_p=float(2 * sps.norm.sf(abs(lr / se_r))))
        else:
            out.update(ratio_ci_low=float("nan"), ratio_ci_high=float("nan"), ratio_p=float("nan"))
    else:
        out.update(ratio=float("nan"), ratio_ci_low=float("nan"), ratio_ci_high=float("nan"), ratio_p=float("nan"))
    return out


# ------------------------------------------------------------------ log-rank
def logrank(time, event, group, strata=None, order=None):
    """The log-rank test (R survdiff, rho = 0), stratified when strata is given.

    Returns {chisq, df, p, groups: [{group, n, observed, expected, oe2_e, oe2_v}]}: chisq and p from statsmodels'
    survdiff, observed and expected events per group computed here (summed over strata)."""
    from statsmodels.duration.survfunc import survdiff
    t = np.asarray(time, float)
    e = (np.asarray(event, float) > 0).astype(int)
    g = np.asarray([str(x) for x in group], dtype=object)
    s = None if strata is None else np.asarray([str(x) for x in strata], dtype=object)
    ok = np.isfinite(t)
    t, e, g = t[ok], e[ok], g[ok]
    s = s[ok] if s is not None else None
    levels = list(order) if order else sorted(set(g))
    levels = [lv for lv in levels if lv in set(g)]
    if len(levels) < 2:
        raise ValueError(f"the log-rank test needs at least two groups with animals, found {levels}")
    codes = np.array([levels.index(x) for x in g])
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            chisq, p = survdiff(t, e, codes, strata=s)
        df = len(levels) - 1
        if not np.isfinite(chisq):
            chisq = p = None
    except np.linalg.LinAlgError:
        chisq = p = None                      # a group out of the risk set at every event time: see below
    O = np.zeros(len(levels))
    E = np.zeros(len(levels))
    V = np.zeros((len(levels), len(levels)))
    for st in (np.unique(s) if s is not None else [None]):
        m = np.ones(len(t), bool) if st is None else (s == st)
        tt, ee, cc = t[m], e[m], codes[m]
        for u in np.unique(tt[ee == 1]):
            at = tt >= u
            n = at.sum()
            d = ((tt == u) & (ee == 1)).sum()
            nk = np.array([(at & (cc == k)).sum() for k in range(len(levels))], float)
            dk = np.array([((tt == u) & (ee == 1) & (cc == k)).sum() for k in range(len(levels))], float)
            O += dk
            E += d * nk / n
            if n > 1:
                V += d * (n - d) / (n - 1) * (np.diag(nk / n) - np.outer(nk, nk) / n ** 2)
    rows = []
    for k, lv in enumerate(levels):
        rows.append({"group": lv, "n": int((g == lv).sum()), "observed": float(O[k]), "expected": float(E[k]),
                     "oe2_e": float((O[k] - E[k]) ** 2 / E[k]) if E[k] > 0 else float("nan"),
                     "oe2_v": float((O[k] - E[k]) ** 2 / V[k, k]) if V[k, k] > 0 else float("nan")})
    note = None
    if chisq is None:
        # singular variance (R's survdiff uses a generalized inverse): the test over the groups that are at risk at
        # some event time, with that many degrees of freedom less one
        keep = [k for k in range(len(levels)) if V[k, k] > 1e-12]
        if len(keep) < 2:
            chisq, p, df = float("nan"), float("nan"), 0
        else:
            sub = keep[:-1]
            d = (O - E)[sub]
            chisq = float(d @ np.linalg.solve(V[np.ix_(sub, sub)], d))
            df = len(keep) - 1
            p = float(sps.chi2.sf(chisq, df))
        note = ("groups never at risk when events happened were left out of the test: "
                + ", ".join(levels[k] for k in range(len(levels)) if k not in keep)) if len(keep) >= 2 else \
            ("the test has no information: at every event time all animals at risk had the event (or only one group "
             "was at risk)")
    out = {"chisq": float(chisq), "df": int(df), "p": float(p), "groups": rows, "stratified": s is not None}
    if note:
        out["note"] = note
    return out


# ------------------------------------------------------------------ Cox proportional hazards
def design(df, covariates, categorical=(), reference=None):
    """The model matrix: numeric covariates as they are, categorical ones as 0/1 columns against a reference level.

    Returns (X array, column names, terms {term: [column indices]}, levels {term: [reference, others...]})."""
    cols, names, terms, levels = [], [], {}, {}
    reference = reference or {}
    for c in covariates:
        v = df[c]
        is_cat = c in categorical or not pd.api.types.is_numeric_dtype(v)
        if is_cat:
            vals = [str(x) for x in v]
            if isinstance(v.dtype, pd.CategoricalDtype):
                lv = [str(x) for x in v.cat.categories if str(x) in set(vals)]
            else:
                lv = sorted(set(vals), key=_natural)
            ref = str(reference.get(c)) if reference.get(c) is not None else lv[0]
            if ref not in lv:
                raise ValueError(f"reference {ref!r} is not a level of {c} ({lv})")
            lv = [ref] + [x for x in lv if x != ref]
            levels[c] = lv
            idx = []
            for x in lv[1:]:
                cols.append(np.array([1.0 if y == x else 0.0 for y in vals]))
                names.append(f"{c}={x}")
                idx.append(len(names) - 1)
            terms[c] = idx
        else:
            cols.append(np.asarray(v, float))
            names.append(c)
            terms[c] = [len(names) - 1]
    X = np.column_stack(cols) if cols else np.zeros((len(df), 0))
    return X, names, terms, levels


def _natural(s):
    try:
        return (0, float(s), "")
    except (TypeError, ValueError):
        return (1, 0.0, str(s))


def cox(time, event, X, names, strata=None, ties="efron", conf=0.95):
    """Fit a Cox model with statsmodels PHReg. Returns {coef, se, z, p, hr, hr_low, hr_high, loglik, loglik0, lrt,
    wald, score (each {chisq, df, p}), concordance, n, events, cov}."""
    from statsmodels.duration.hazard_regression import PHReg
    t = np.asarray(time, float)
    e = (np.asarray(event, float) > 0).astype(int)
    X = np.asarray(X, float)
    kw = {"strata": np.asarray([str(x) for x in strata])} if strata is not None else {}
    model = PHReg(t, X, status=e, ties=ties, **kw)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res = model.fit(disp=False)
    b = np.asarray(res.params, float)
    cov = np.asarray(res.cov_params(), float)
    se = np.sqrt(np.diag(cov))
    z = b / se
    p = 2 * sps.norm.sf(np.abs(z))
    q = float(sps.norm.ppf(0.5 + conf / 2))
    k = len(b)
    ll1 = float(model.loglike(b))
    ll0 = float(model.loglike(np.zeros(k)))
    lrt = 2 * (ll1 - ll0)
    try:
        wald = float(b @ np.linalg.solve(cov, b))
    except np.linalg.LinAlgError:
        wald = float("nan")
    u0 = np.asarray(model.score(np.zeros(k)), float)
    i0 = -np.asarray(model.hessian(np.zeros(k)), float)
    try:
        score = float(u0 @ np.linalg.solve(i0, u0))
    except np.linalg.LinAlgError:
        score = float("nan")
    with np.errstate(over="ignore", invalid="ignore"):
        hr, lo, hi = np.exp(b), np.exp(b - q * se), np.exp(b + q * se)
    out = {"names": list(names), "coef": b, "se": se, "z": z, "p": p, "hr": hr, "hr_low": lo, "hr_high": hi,
           "cov": cov, "loglik": ll1, "loglik0": ll0, "n": int(len(t)), "events": int(e.sum()), "ties": ties}
    for nm, chi in (("lrt", lrt), ("wald", wald), ("score", score)):
        out[nm] = {"chisq": float(chi), "df": k, "p": float(sps.chi2.sf(chi, k))}
    out["concordance"] = concordance(t, e, X @ b, strata)
    return out


def concordance(time, event, risk, strata=None):
    """Harrell's C as R's concordance(): over comparable pairs (the shorter time is an event), concordant when the
    one who failed first had the higher risk score; ties in the score count 1/2. Pairs tied on time are not
    comparable, except that an event before a censoring at the same time is (R counts it)."""
    t = np.asarray(time, float)
    e = np.asarray(event, int)
    r = np.asarray(risk, float)
    s = np.zeros(len(t), int) if strata is None else pd.factorize(np.asarray([str(x) for x in strata]))[0]
    conc = disc = tied = 0.0
    for i in np.flatnonzero(e == 1):
        later = (s == s[i]) & ((t > t[i]) | ((t == t[i]) & (e == 0)))
        if not later.any():
            continue
        rr = r[later]
        d = np.round(r[i] - rr, 12)
        conc += (d > 0).sum()
        disc += (d < 0).sum()
        tied += (d == 0).sum()
    tot = conc + disc + tied
    return float((conc + tied / 2) / tot) if tot else float("nan")


# ------------------------------------------------------------------ proportional hazards: cox.zph
def _gtime(transform, t_events, time, event):
    if transform == "identity":
        return t_events.copy()
    if transform == "log":
        return np.log(t_events)
    if transform == "rank":
        return sps.rankdata(t_events)
    if transform == "km":
        c = km(time, event)
        out = np.empty(len(t_events))
        for j, u in enumerate(t_events):
            k = np.searchsorted(c["times"], u, side="left") - 1     # last event time strictly before u
            out[j] = 1.0 - (c["surv"][k] if k >= 0 else 1.0)
        return out
    raise ValueError("transform is 'km', 'identity', 'log' or 'rank'")


def zph(time, event, X, beta, terms, strata=None, transform="km", cov=None):
    """R's cox.zph score tests of proportional hazards (survival >= 3.0) for a fitted Cox model.

    terms: {term: [column indices]} (a factor is one term). Returns {transform, terms: {term: {chisq, df, p}},
    global: {chisq, df, p}, residuals: DataFrame(time, g, <column>... scaled Schoenfeld residuals)}."""
    t = np.asarray(time, float)
    e = (np.asarray(event, float) > 0).astype(int)
    X = np.asarray(X, float)
    beta = np.asarray(beta, float)
    p = X.shape[1]
    s = np.zeros(len(t), int) if strata is None else pd.factorize(np.asarray([str(x) for x in strata]))[0]
    w = np.exp(X @ beta)
    # one row per death (tied deaths share the Efron-averaged mean)
    death_t, death_resid, blocks = [], [], []      # blocks: (time, V summed over the Efron steps, residual sum)
    for st in np.unique(s):
        m = s == st
        tt, ee, XX, ww = t[m], e[m], X[m], w[m]
        for u in np.unique(tt[ee == 1]):
            R = tt >= u
            D = (tt == u) & (ee == 1)
            d = int(D.sum())
            S0, S1 = ww[R].sum(), (ww[R, None] * XX[R]).sum(0)
            S2 = (ww[R, None, None] * XX[R, :, None] * XX[R, None, :]).sum(0)
            D0, D1 = ww[D].sum(), (ww[D, None] * XX[D]).sum(0)
            D2 = (ww[D, None, None] * XX[D, :, None] * XX[D, None, :]).sum(0)
            xbar_sum = np.zeros(p)
            Vsum = np.zeros((p, p))
            for k in range(d):
                f = k / d
                s0, s1, s2 = S0 - f * D0, S1 - f * D1, S2 - f * D2
                xb = s1 / s0
                xbar_sum += xb
                Vsum += s2 / s0 - np.outer(xb, xb)
            xbar = xbar_sum / d
            for i in np.flatnonzero(D):
                death_t.append(u)
                death_resid.append(XX[i] - xbar)
            blocks.append((u, d, Vsum, XX[D].sum(0) - xbar_sum))
    death_t = np.asarray(death_t, float)
    gt_death = _gtime(transform, death_t, t, e)
    gmean = gt_death.mean() if len(gt_death) else 0.0
    gmap = {}
    for u, g in zip(death_t, gt_death):
        gmap.setdefault(u, g - gmean)
    u_vec = np.zeros(p)
    imat = np.zeros((2 * p, 2 * p))
    for u, d, Vsum, rsum in blocks:
        g = gmap[u]
        u_vec += g * rsum
        imat[:p, :p] += Vsum
        imat[:p, p:] += g * Vsum
        imat[p:, :p] += g * Vsum
        imat[p:, p:] += g * g * Vsum
    out = {"transform": transform, "terms": {}}
    for term, idx in terms.items():
        sub = list(range(p)) + [p + j for j in idx]
        vec = np.r_[np.zeros(p), u_vec[idx]]
        chi = float(vec @ np.linalg.solve(imat[np.ix_(sub, sub)], vec))
        out["terms"][term] = {"chisq": chi, "df": len(idx), "p": float(sps.chi2.sf(chi, len(idx)))}
    vec = np.r_[np.zeros(p), u_vec]
    chi = float(vec @ np.linalg.solve(imat, vec))
    out["global"] = {"chisq": chi, "df": p, "p": float(sps.chi2.sf(chi, p))}
    if cov is not None and len(death_resid):
        r = np.asarray(death_resid)
        scaled = beta[None, :] + len(death_resid) * r @ np.asarray(cov)
        out["residuals"] = pd.DataFrame({"time": death_t, "g": gt_death, **{f"c{j}": scaled[:, j] for j in range(p)}})
    return out
