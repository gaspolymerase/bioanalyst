"""Observed category counts against expected ratios (genotypes against Mendelian ratios, sex ratios, phenotype
classes): a goodness-of-fit test and proportions with confidence intervals. No model is involved.

- Pearson's chi-square goodness of fit when every expected count is at least 5 (Cochran 1954); otherwise the exact
  multinomial test: p is the total probability, under the expected ratios, of every table of n counts that is no
  more likely than the one observed (for two categories this is the exact binomial test). Exact enumeration is used
  up to EXACT_MAX tables; beyond that a seeded Monte Carlo estimate of the same p (MC_DRAWS draws).
- Per category: the observed proportion with a Wilson score interval (Wilson 1927) and Goodman's simultaneous
  intervals for all categories at once (Goodman 1965), the expected proportion, and the adjusted residual
  (O - E) / sqrt(n p (1 - p)), which says which category departs from the expectation.
"""

import math

import numpy as np
from scipy import stats as sps
from scipy.special import gammaln

EXACT_MAX = 2_000_000       # tables enumerated exactly
MC_DRAWS = 200_000
MIN_EXPECTED = 5.0
REL_TOL = 1e-7              # tables as likely as the observed one (within rounding) count as "no more likely"

PRESETS = {"1:2:1": [1, 2, 1], "3:1": [3, 1], "1:1": [1, 1], "9:3:3:1": [9, 3, 3, 1], "1:1:1:1": [1, 1, 1, 1],
           "9:3:4": [9, 3, 4], "9:7": [9, 7], "12:3:1": [12, 3, 1], "15:1": [15, 1], "2:1": [2, 1]}


class RatioError(ValueError):
    pass


def parse_expected(expected, categories):
    """Expected ratios as {category: weight}: a dict by category, a list in the categories' order, or a ratio
    string "1:2:1" (also the presets) in the categories' order. Returns the weights as proportions."""
    cats = list(categories)
    if isinstance(expected, str):
        txt = expected.strip()
        parts = PRESETS.get(txt) or [p for p in txt.replace(" ", "").split(":") if p]
        try:
            w = [float(x) for x in parts]
        except ValueError:
            raise RatioError(f"expected {expected!r} is not a ratio like 1:2:1") from None
        if len(w) != len(cats):
            raise RatioError(f"expected ratio {expected!r} has {len(w)} parts but there are {len(cats)} categories "
                             f"({', '.join(cats)}); give them in the same order or as {{category: weight}}")
        weights = dict(zip(cats, w))
    elif isinstance(expected, (list, tuple)):
        if len(expected) != len(cats):
            raise RatioError(f"expected has {len(expected)} values for {len(cats)} categories")
        weights = dict(zip(cats, (float(x) for x in expected)))
    elif isinstance(expected, dict):
        weights = {str(k): float(v) for k, v in expected.items()}
        extra = sorted(set(weights) - set(cats))
        missing = sorted(set(cats) - set(weights))
        if extra or missing:
            raise RatioError(f"expected and counts name different categories (only in expected: {extra}; only in "
                             f"counts: {missing})")
    else:
        raise RatioError("expected is a ratio string (1:2:1), a list in the categories' order or {category: weight}")
    if any(not math.isfinite(v) or v < 0 for v in weights.values()) or sum(weights.values()) <= 0:
        raise RatioError("expected weights must be non-negative numbers with a positive sum")
    tot = sum(weights.values())
    return {c: weights[c] / tot for c in cats}


def _compositions(n, k):
    """Every vector of k non-negative integers summing to n, as an (m, k) array."""
    if k == 1:
        return np.array([[n]], dtype=np.int64)
    rows = []
    for first in range(n + 1):
        rest = _compositions(n - first, k - 1)
        rows.append(np.column_stack([np.full(len(rest), first, dtype=np.int64), rest]))
    return np.vstack(rows)


def _n_tables(n, k):
    return math.comb(n + k - 1, k - 1)


def _logpmf(x, n, logp):
    with np.errstate(invalid="ignore"):
        terms = np.where(x > 0, x * logp, 0.0)
    return gammaln(n + 1) - gammaln(x + 1).sum(axis=-1) + terms.sum(axis=-1)


def exact_multinomial_p(observed, probs, seed=0):
    """(p, method): the exact multinomial goodness-of-fit p-value (probability ordering), by enumeration or, for
    very many possible tables, a seeded Monte Carlo estimate."""
    x = np.asarray(observed, dtype=np.int64)
    p = np.asarray(probs, float)
    n, k = int(x.sum()), len(x)
    if (x[p == 0] > 0).any():
        return 0.0, "exact multinomial"
    keep = p > 0
    x, p = x[keep], p[keep]
    k = len(x)
    if k == 1:
        return 1.0, "exact multinomial"
    logp = np.log(p)
    obs = _logpmf(x[None, :], n, logp)[0]
    if _n_tables(n, k) <= EXACT_MAX:
        tables = _compositions(n, k)
        lp = _logpmf(tables, n, logp)
        pv = float(np.exp(lp[lp <= obs + math.log1p(REL_TOL)]).sum())
        return min(1.0, pv), ("exact binomial" if k == 2 else "exact multinomial")
    rng = np.random.default_rng(seed)
    draws = rng.multinomial(n, p, size=MC_DRAWS)
    lp = _logpmf(draws, n, logp)
    hits = int((lp <= obs + math.log1p(REL_TOL)).sum())
    return (hits + 1) / (MC_DRAWS + 1), f"exact multinomial (Monte Carlo, {MC_DRAWS} draws)"


def wilson(x, n, conf=0.95):
    if n <= 0:
        return float("nan"), float("nan")
    z = float(sps.norm.ppf(0.5 + conf / 2))
    ph = x / n
    den = 1 + z * z / n
    mid = (ph + z * z / (2 * n)) / den
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return max(0.0, mid - half), min(1.0, mid + half)


def goodman(counts, conf=0.95):
    """Goodman's simultaneous intervals for multinomial proportions: [(low, high)] per category."""
    x = np.asarray(counts, float)
    n, k = x.sum(), len(x)
    if n <= 0:
        return [(float("nan"), float("nan"))] * k
    a = float(sps.chi2.ppf(1 - (1 - conf) / k, 1))
    root = np.sqrt(a * (a + 4 * x * (n - x) / n))
    lo = (a + 2 * x - root) / (2 * (n + a))
    hi = (a + 2 * x + root) / (2 * (n + a))
    return [(max(0.0, float(l)), min(1.0, float(h))) for l, h in zip(lo, hi)]


def ratio_test(counts, expected, method="auto", conf=0.95):
    """Test observed counts {category: count} against expected ratios. method: auto (chi-square when every expected
    count is >= 5, else exact), chisq, exact. Returns a dict with the test, p, and one row per category."""
    cats = [str(c) for c in counts]
    obs = []
    for c, v in counts.items():
        f = float(v)
        if not math.isfinite(f) or f < 0 or abs(f - round(f)) > 1e-9:
            raise RatioError(f"count for {c!r} is {v!r}: counts must be whole numbers >= 0")
        obs.append(int(round(f)))
    if len(cats) < 2:
        raise RatioError("give at least two categories")
    n = sum(obs)
    if n == 0:
        raise RatioError("all counts are 0")
    probs = parse_expected(expected, cats)
    p = np.array([probs[c] for c in cats])
    exp = n * p
    small = [c for c, e in zip(cats, exp) if e < MIN_EXPECTED]
    if method not in ("auto", "chisq", "exact"):
        raise RatioError("method is auto, chisq or exact")
    use = method if method != "auto" else ("exact" if small else "chisq")
    out = {"n": n, "categories": cats, "min_expected": float(exp.min()), "small_expected": small}
    pos = p > 0
    if use == "chisq":
        if (np.asarray(obs)[~pos] > 0).any():
            chisq, pv = float("inf"), 0.0
        else:
            o, e = np.asarray(obs, float)[pos], exp[pos]
            chisq = float(((o - e) ** 2 / e).sum())
            pv = float(sps.chi2.sf(chisq, int(pos.sum()) - 1))
        out.update(test="chi-square goodness of fit", method="chisq", chisq=chisq, df=int(pos.sum()) - 1, p=pv)
    else:
        pv, how = exact_multinomial_p(obs, p)
        out.update(test=f"{how} goodness-of-fit test", method="exact", p=pv)
    gm = goodman(obs, conf)
    rows = []
    for c, o, pe, e, (gl, gh) in zip(cats, obs, p, exp, gm):
        wl, wh = wilson(o, n, conf)
        sd = math.sqrt(n * pe * (1 - pe)) if 0 < pe < 1 else float("nan")
        rows.append({"category": c, "observed": o, "expected": float(e), "observed_prop": o / n,
                     "expected_prop": float(pe), "ci_low": wl, "ci_high": wh, "simul_ci_low": gl, "simul_ci_high": gh,
                     "adj_residual": (o - e) / sd if sd and math.isfinite(sd) and sd > 0 else float("nan")})
    out["rows"] = rows
    if method == "chisq" and small:
        out["warning"] = (f"expected counts below {MIN_EXPECTED:g} for {', '.join(small)}: the chi-square "
                          "approximation is poor; use method='exact' (the default chooses it)")
    return out
