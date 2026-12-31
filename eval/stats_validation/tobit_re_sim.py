"""Type-I error, CI coverage and power of the random-intercept Tobit comparison (stats_tobit_re.compare_tobit_re) for
paired and repeated designs, by simulation.

n subjects, each measured once per group (paired: 2 groups; repeated: 3). y = u_subject + e, u ~ N(0, sd_u^2),
e ~ N(0, 1); every value below a common LLOQ is left-censored at it. The LLOQ is the `cens` quantile of a control
value's distribution N(0, sd_u^2 + 1), so under the null each group has about that fraction censored. Under the
alternative the last group is shifted by 1 (within-subject SD). Per data set:
  F       the likelihood-ratio statistic read as F = (exp(LR/m) - 1) df2 / q, m = observations - subjects, df2 = m - q
          (what compare_tobit_re reports; exactly the paired t / repeated-measures ANOVA without censoring);
  chi     the plain likelihood-ratio p against chi-square(q);
  cov_t   coverage of the reported 95% interval of the first contrast (covariance scaled by m / df2, t(df2) quantile);
  cov_z   coverage of the plain Wald z interval;
  power   share of F p < 0.05 under the alternative.
Data sets the model refuses (a group with no measured value) or that do not converge are counted as skipped.
Usage:
    python eval/stats_validation/tobit_re_sim.py 250 eval/stats_validation/tobit_re_sim.json [processes]
"""
import json
import math
import sys
import warnings
from multiprocessing import Pool

import numpy as np
from scipy import stats as sps

warnings.simplefilter("ignore")


def one_cell(args):
    design, n, cens, sd_u, reps, seed = args
    from benchanalyst.stats import StatsError
    from benchanalyst.stats_tobit_re import compare_tobit_re
    rng = np.random.default_rng(seed)
    levels = ["A", "B"] if design == "paired" else ["A", "B", "C"]
    lloq = float(sps.norm.ppf(cens) * math.sqrt(sd_u ** 2 + 1)) if cens > 0 else -math.inf
    acc = {"F": 0, "chi": 0, "cov_t": 0, "cov_z": 0, "power": 0, "cov_t_alt": 0}
    done = done_alt = skipped = 0
    for r in range(reps):
        u = rng.normal(0, sd_u, n)
        e = rng.normal(0, 1, (n, len(levels)))
        for shift in (0.0, 1.0):
            vals, cz, groups, subj = {}, {}, {}, {}
            for i in range(n):
                for j, g in enumerate(levels):
                    k = f"{g}{i}"
                    v = u[i] + e[i, j] + (shift if j == len(levels) - 1 else 0.0)
                    groups[k], subj[k] = g, f"s{i}"
                    if v < lloq:
                        cz[k] = {"side": "below", "limit": lloq}
                    else:
                        vals[k] = float(v)
            try:
                res, _ = compare_tobit_re(vals, cz, groups, subj, design, levels)
            except StatsError:
                skipped += 1
                continue
            if not res.get("tested"):
                skipped += 1
                continue
            first = res["effect"] if "difference" in res["effect"] else \
                next(p for p in res["pairwise"] if p["contrast"] == f"{levels[-1]} - {levels[0]}")
            true = shift
            if shift == 0.0:
                done += 1
                acc["F"] += res["p"] < 0.05
                acc["chi"] += res["p_chisq"] < 0.05
                acc["cov_t"] += first["ci_low"] <= true <= first["ci_high"]
                acc["cov_z"] += first["ci_low_z"] <= true <= first["ci_high_z"]
            else:
                done_alt += 1
                acc["power"] += res["p"] < 0.05
                acc["cov_t_alt"] += first["ci_low"] <= true <= first["ci_high"]
    out = {"design": design, "n_subjects": n, "censored": cens, "sd_subject": sd_u, "reps": reps, "done": done,
           "done_alt": done_alt, "skipped": skipped}
    for k in ("F", "chi", "cov_t", "cov_z"):
        out[k] = acc[k] / done if done else None
    for k in ("power", "cov_t_alt"):
        out[k] = acc[k] / done_alt if done_alt else None
    return out


if __name__ == "__main__":
    reps = int(sys.argv[1])
    out_path = sys.argv[2]
    procs = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    cells = [(d, n, c, s, reps, 1000 + i) for i, (d, n, c, s) in enumerate(
        (d, n, c, s) for d in ("paired", "repeated") for n in (4, 6, 10, 20) for c in (0.3, 0.5) for s in (1.0,))]
    cells += [(d, 6, 0.3, 2.0, reps, 2000 + i) for i, d in enumerate(("paired", "repeated"))]
    rows = []
    with Pool(procs) as pool:
        for r in pool.imap_unordered(one_cell, cells):
            rows.append(r)
            print(f"{r['design']:9s} n={r['n_subjects']:2d} cens={r['censored']:.1f} sd_u={r['sd_subject']:.0f} "
                  f"F={r['F']:.3f} chi={r['chi']:.3f} cov_t={r['cov_t']:.3f} cov_z={r['cov_z']:.3f} "
                  f"power={r['power']:.3f} cov_t_alt={r['cov_t_alt']:.3f} skipped={r['skipped']}", flush=True)
    rows.sort(key=lambda r: (r["design"], r["sd_subject"], r["n_subjects"], r["censored"]))
    with open(out_path, "w") as fh:
        json.dump({"reps": reps, "rows": rows}, fh, indent=1)
