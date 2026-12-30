"""Type-I error, CI coverage and power of the Tobit two-group comparison (stats.compare_tobit), by simulation.

Two groups of n normal values (SD 1); every value below a common LLOQ is left-censored at it. The LLOQ is the
`cens` quantile of the control distribution, so under the null both groups have that fraction censored; under the
alternative the second group is shifted by 1 SD (fewer censored). For each data set the model is fitted with and
without the group term (stats.tobit_fit) and compared with:
  chi     the likelihood-ratio p against chi-square(1), as AER::tobit reports it;
  F_all   the likelihood-ratio statistic read as F = (exp(LR/N) - 1)(N - 2) on 1 and N - 2 df (what compare_tobit
          reports; exactly the t-test when nothing is censored);
  F_meas  the same with N - 2 replaced by (measured values - 2) (a more conservative variant, not used);
  cov_z   coverage of the Wald z 95% interval; cov_t_all: the interval with the covariance scaled by N/(N - 2) and a
          t(N - 2) quantile (what compare_tobit reports); *_alt: the same under the alternative.
Data sets where a group has no measured value are skipped (compare_tobit refuses them). Usage:
    python eval/stats_validation/tobit_sim.py 3000 eval/stats_validation/tobit_sim.json   (about 25 minutes)
"""
import json, sys, math, warnings
import numpy as np
from scipy import stats as sps
from benchanalyst import stats
warnings.simplefilter("ignore")
reps = int(sys.argv[1]); out_path = sys.argv[2]
cells = [(c, n) for c in (0.0, 0.3, 0.5, 0.7) for n in (4, 6, 8, 10, 15, 20, 40)]
rng = np.random.default_rng(7)
rows = []
for cens, n in cells:
    lloq = sps.norm.ppf(cens) if cens > 0 else -np.inf
    acc = {k: 0 for k in ("chi", "F_all", "F_meas", "cov_z", "cov_t_all", "cov_t_meas")}
    alt = {"cov_z_alt": 0, "cov_t_all_alt": 0, "power_chi_alt": 0, "power_F_all_alt": 0}
    done = done_alt = 0
    for r in range(reps):
        a = rng.normal(0, 1, n); b = rng.normal(0, 1, n)
        y = np.r_[a, b]; st = np.where(y < lloq, -1, 0); y = np.where(st < 0, lloq, y)
        X = np.c_[np.ones(2 * n), np.r_[np.zeros(n), np.ones(n)]]
        if (st[:n] == 0).sum() == 0 or (st[n:] == 0).sum() == 0:
            continue
        f1 = stats.tobit_fit(y, st, X); f0 = stats.tobit_fit(y, st, X[:, :1])
        if not (f1["converged"] and f0["converged"]):
            continue
        done += 1
        N, k = 2 * n, 2
        m = int((st == 0).sum())
        lr = max(0.0, 2 * (f1["loglik"] - f0["loglik"]))
        acc["chi"] += sps.chi2.sf(lr, 1) < 0.05
        for key, d2 in (("F_all", N - k), ("F_meas", max(1, m - k))):
            F = (math.exp(lr / N) - 1) * d2
            acc[key] += sps.f.sf(F, 1, d2) < 0.05
        se = f1["se"][1]; d = f1["coef"][1]
        acc["cov_z"] += abs(d) <= 1.959964 * se
        for key, d2 in (("cov_t_all", N - k), ("cov_t_meas", max(1, m - k))):
            acc[key] += abs(d) <= sps.t.ppf(0.975, d2) * se * math.sqrt(N / (N - k))
        b2 = rng.normal(1.0, 1, n)                      # the alternative: a shift of 1 SD (less censored in b)
        y = np.r_[a, b2]; st = np.where(y < lloq, -1, 0); y = np.where(st < 0, lloq, y)
        if (st[:n] == 0).sum() and (st[n:] == 0).sum():
            f1 = stats.tobit_fit(y, st, X); f0 = stats.tobit_fit(y, st, X[:, :1])
            if f1["converged"] and f0["converged"]:
                done_alt += 1
                lr = max(0.0, 2 * (f1["loglik"] - f0["loglik"]))
                se = f1["se"][1]; d = f1["coef"][1]
                alt["cov_z_alt"] += abs(d - 1.0) <= 1.959964 * se
                alt["cov_t_all_alt"] += abs(d - 1.0) <= sps.t.ppf(0.975, N - k) * se * math.sqrt(N / (N - k))
                alt["power_chi_alt"] += sps.chi2.sf(lr, 1) < 0.05
                alt["power_F_all_alt"] += sps.f.sf((math.exp(lr / N) - 1) * (N - k), 1, N - k) < 0.05
    row = {"cens": cens, "n": n, "fitted": done, **{k: round(v / done, 4) for k, v in acc.items()},
           "fitted_alt": done_alt, **{k: round(v / max(done_alt, 1), 4) for k, v in alt.items()}}
    print(json.dumps(row), flush=True); rows.append(row)
json.dump(rows, open(out_path, "w"), indent=1)
