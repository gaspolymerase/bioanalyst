"""Analysis of the confirmatory study exactly as registered in eval/CONFIRMATORY.md (written before its first run).

    python eval/confirmatory_stats.py --from-scores results/2026-12-03-confirmatory-r2/stats/scores.csv   # from the bundle
    python eval/confirmatory_stats.py --arm BA=DIR:agent --arm SB=DIR:sandbox --arm BI=DIR:biomni --arm CC=DIR:claude \
        [--arm BA-O=DIR:agent] --scrna c_liver_cd45neg,... --donors H21.33.044,... --out RESULTS_DIR

DIR is a results folder with scrna/<prefix>_<task>_r<rep>/ and seaad/<prefix>_<donor>_NEUN?_r<rep>/ run folders (the
held-out, Claude Code and Biomni suites' layout). Writes scores.csv (run level), tasks.csv (task level), tests.json and
a summary on stdout. `--selftest` checks the statistics on simulated data.

`--data DIR` (added for round 4, eval/CONFIRMATORY-4.md) reads labels/<task>_celltypes.csv and task_scrna_<task>/ from
DIR instead of the course data folder. Nothing else changes: the scoring and the statistics are as registered.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
D = Path.home() / "Code/cs2680-scratch/benchanalyst-data"
CAP = 2.0          # SEA-AD: errors above 200%, and runs without the per-layer table, count as 2.0
REPS = (1, 2, 3)
PRIMARY = [("scrna", "BA", "SB"), ("scrna", "BA", "BI"), ("seaad", "BA", "SB"), ("seaad", "BA", "BI")]


# ------------------------------------------------------------------ scoring
def score_scrna(run, task):
    if not (run / "cell_labels.csv").exists():
        return 0.0
    p = subprocess.run([sys.executable, str(HERE / "score_annotation.py"), "--labels",
                        str(D / f"labels/{task}_celltypes.csv"), "--run", str(run)], capture_output=True, text=True)
    try:
        v = json.loads(p.stdout).get("ari")
    except json.JSONDecodeError:
        v = None
    return 0.0 if v is None or not np.isfinite(v) else float(v)


def score_seaad(run, donor):
    import score_seaad_neun as sn
    rec, _ = sn.one(D / f"labels/seaad_{donor}_NEUN.csv", run)
    v = rec.get("median_rel_err")
    if v is None or not np.isfinite(v) or rec.get("missing_layers"):
        return CAP
    return float(min(v, CAP))


def completed(run, task_dir):
    from benchanalyst.outputs_check import check
    meta = run / "meta.json"
    fin = False
    m = json.loads(meta.read_text()) if meta.exists() else {}
    if "finished" in m or "status" in m:
        fin = bool(m.get("finished", m.get("status") == "finished"))
    elif (run / "trajectory.jsonl").exists():          # Claude Code (its meta.json holds only wall_s): the stream's result
        for line in (run / "trajectory.jsonl").read_text().splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") == "result":
                fin = not e.get("is_error")
    sheet = (task_dir / "task.md").read_text() if (task_dir / "task.md").exists() else ""
    return bool(fin and not check(sheet, run, task_dir))


def collect(arms, scrna, donors):
    rows = []
    for arm, (base, prefix) in arms.items():
        for t in scrna:
            for r in REPS:
                run = base / "scrna" / f"{prefix}_{t}_r{r}"
                rows.append({"arm": arm, "assay": "scrna", "task": t, "rep": r, "exists": run.exists(),
                             "score": score_scrna(run, t) if run.exists() else np.nan,
                             "completed": completed(run, D / f"task_scrna_{t}") if run.exists() else False})
        for dn in donors:
            for r in REPS:
                run = next((p for p in (base / "seaad" / f"{prefix}_{dn}_r{r}", base / "seaad" / f"{prefix}_{dn}_NEUN_r{r}")
                            if p.exists()), base / "seaad" / f"{prefix}_{dn}_r{r}")
                rows.append({"arm": arm, "assay": "seaad", "task": dn, "rep": r, "exists": run.exists(),
                             "score": score_seaad(run, dn) if run.exists() else np.nan,
                             "completed": completed(run, D / f"task_seaad_{dn}_NEUN") if run.exists() else False})
    return pd.DataFrame(rows)


# --------------------------------------------------------------- statistics
def holm(ps):
    order = np.argsort(ps)
    adj = np.empty(len(ps))
    run = 0.0
    for k, i in enumerate(order):
        run = max(run, (len(ps) - k) * ps[i])
        adj[i] = min(1.0, run)
    return adj


def boot_diff(runs_a, runs_b, n=10000, seed=0):
    """Mean over tasks of (mean of A's runs - mean of B's runs), resampling tasks and runs within tasks."""
    rng = np.random.default_rng(seed)
    tasks = sorted(set(runs_a) & set(runs_b))
    A = [np.asarray(runs_a[t], float) for t in tasks]
    B = [np.asarray(runs_b[t], float) for t in tasks]
    out = np.empty(n)
    for i in range(n):
        idx = rng.integers(0, len(tasks), len(tasks))
        out[i] = np.mean([rng.choice(A[j], len(A[j])).mean() - rng.choice(B[j], len(B[j])).mean() for j in idx])
    return np.percentile(out, [2.5, 97.5])


def compare(df, assay, a, b, alternative):
    """alternative: 'greater' (A's score higher is better, scRNA) or 'less' (A's error lower is better, SEA-AD)."""
    d = df[(df.assay == assay) & df.arm.isin([a, b]) & df.exists]
    task = d.groupby(["arm", "task"]).score.mean().unstack(0).dropna()
    if a not in task or b not in task or len(task) < 2:
        return None
    diff = task[a] - task[b]
    runs = {arm: d[d.arm == arm].groupby("task").score.apply(list).to_dict() for arm in (a, b)}
    lo, hi = boot_diff(runs[a], runs[b])
    nz = diff[diff != 0]
    w = stats.wilcoxon(nz, alternative=alternative, method="exact") if len(nz) else None
    t = stats.ttest_rel(task[a], task[b], alternative=alternative)
    better = int((diff > 0).sum() if alternative == "greater" else (diff < 0).sum())
    res = {"assay": assay, "a": a, "b": b, "n_tasks": int(len(task)), "mean_a": float(task[a].mean()),
           "mean_b": float(task[b].mean()), "mean_diff": float(diff.mean()), "ci95": [float(lo), float(hi)],
           "a_better_tasks": better, "wilcoxon_p": float(w.pvalue) if w is not None else 1.0,
           "t_p": float(t.pvalue), "alternative": alternative}
    try:
        import statsmodels.formula.api as smf
        dd = d[["arm", "task", "score"]].copy()
        dd["is_a"] = (dd.arm == a).astype(int)
        m = smf.mixedlm("score ~ is_a", dd, groups=dd["task"]).fit(reml=True)
        res["mixed_coef"], res["mixed_p_two_sided"] = float(m.params["is_a"]), float(m.pvalues["is_a"])
    except Exception as e:  # noqa: BLE001 - sensitivity analysis only
        res["mixed_error"] = str(e)[:120]
    return res


def secondary(df, assay, a, b):
    d = df[(df.assay == assay) & df.arm.isin([a, b]) & df.exists]
    comp = d.groupby(["arm", "task"]).completed.mean().unstack(0).dropna()
    sd = d.groupby(["arm", "task"]).score.std().unstack(0).dropna()
    out = {"assay": assay, "a": a, "b": b}
    if a in comp and b in comp and len(comp) > 1:
        dz = (comp[a] - comp[b])
        out["completion"] = {"a": float(comp[a].mean()), "b": float(comp[b].mean()),
                             "wilcoxon_p_two_sided": float(stats.wilcoxon(dz[dz != 0]).pvalue) if (dz != 0).sum() else 1.0}
    if a in sd and b in sd and len(sd) > 1:
        dz = (sd[a] - sd[b])
        out["run_sd"] = {"a_median": float(sd[a].median()), "b_median": float(sd[b].median()),
                         "wilcoxon_p_two_sided": float(stats.wilcoxon(dz[dz != 0]).pvalue) if (dz != 0).sum() else 1.0}
    return out


def analyse(df):
    prim = [compare(df, assay, a, b, "greater" if assay == "scrna" else "less") for assay, a, b in PRIMARY]
    ok = [p for p in prim if p is not None]
    for p, adj in zip(ok, holm(np.array([p["wilcoxon_p"] for p in ok]))):
        p["holm_p"] = float(adj)
        p["significant"] = bool(adj < 0.05)
    cc = []
    if "CC" in set(df.arm):
        for assay in ("scrna", "seaad"):
            r = compare(df, assay, "BA", "CC", "two-sided")
            if r:
                if assay == "seaad":
                    r["noninferior_margin"] = 0.10
                    r["noninferior"] = bool(r["ci95"][1] < 0.10)
                cc.append(r)
    sec = [secondary(df, assay, "BA", b) for assay in ("scrna", "seaad") for b in sorted(set(df.arm) - {"BA"})]
    return {"primary": prim, "vs_claude_code": cc, "secondary": sec}


# ----------------------------------------------------------------- selftest
def selftest():
    rng = np.random.default_rng(1)
    rows = []
    for t in range(10):
        base = rng.uniform(0.3, 0.8)
        for arm, eff in (("BA", 0.1), ("SB", 0.0), ("BI", -0.05)):
            for r in REPS:
                rows.append({"arm": arm, "assay": "scrna", "task": f"t{t}", "rep": r, "exists": True, "completed": True,
                             "score": base + eff + rng.normal(0, 0.05)})
    for t in range(12):
        base = rng.uniform(0.2, 0.8)
        for arm, eff in (("BA", -0.15), ("SB", 0.0), ("BI", 0.1)):
            for r in REPS:
                rows.append({"arm": arm, "assay": "seaad", "task": f"d{t}", "rep": r, "exists": True, "completed": True,
                             "score": base + eff + rng.normal(0, 0.05)})
    res = analyse(pd.DataFrame(rows))
    assert all(p["significant"] for p in res["primary"]), res["primary"]
    # no effect: BA is SB with fresh noise, so nothing should be significant (usually)
    null = pd.DataFrame(rows)
    sb = null[null.arm == "SB"].set_index(["assay", "task", "rep"]).score
    for arm in ("BA", "BI"):
        m = null.arm == arm
        null.loc[m, "score"] = [sb[(x.assay, x.task, x.rep)] + rng.normal(0, 0.05) for x in null[m].itertuples()]
    res0 = analyse(null)
    assert sum(p["significant"] for p in res0["primary"]) <= 1, res0["primary"]
    print("selftest ok:", [(p["assay"], p["b"], round(p["holm_p"], 4), round(p["mean_diff"], 3)) for p in res["primary"]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", action="append", default=[], help="NAME=DIR:PREFIX")
    ap.add_argument("--scrna", default="")
    ap.add_argument("--donors", default="")
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--data", help="the folder with labels/ and task_scrna_<task>/ (default: the course data folder)")
    ap.add_argument("--from-scores", help="a scores.csv written by an earlier run (results/<round>/stats/scores.csv): "
                    "redo the registered analysis from the run-level scores, without the run folders")
    a = ap.parse_args()
    if a.data:
        global D
        D = Path(a.data).expanduser()
    if a.selftest:
        selftest()
        return
    if a.from_scores:
        df = pd.read_csv(a.from_scores)
        df["exists"] = df["exists"].astype(str).str.lower().eq("true")
        df["completed"] = df["completed"].astype(str).str.lower().eq("true")
        res = analyse(df)
        if a.out:
            Path(a.out).mkdir(parents=True, exist_ok=True)
            (Path(a.out) / "tests.json").write_text(json.dumps(res, indent=1))
        report(res)
        return
    arms = {}
    for s in a.arm:
        name, rest = s.split("=", 1)
        base, prefix = rest.rsplit(":", 1)
        arms[name] = (Path(base), prefix)
    df = collect(arms, [x for x in a.scrna.split(",") if x], [x for x in a.donors.split(",") if x])
    res = analyse(df)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "scores.csv", index=False)
    df.groupby(["assay", "arm", "task"]).agg(score=("score", "mean"), sd=("score", "std"), runs=("exists", "sum"),
                                             completed=("completed", "mean")).to_csv(out / "tasks.csv")
    (out / "tests.json").write_text(json.dumps(res, indent=1))
    report(res)


def report(res):
    for p in res["primary"]:
        if p:
            print(f"{p['assay']:5s} {p['a']} vs {p['b']}: {p['mean_a']:.3f} vs {p['mean_b']:.3f}, diff {p['mean_diff']:+.3f} "
                  f"[{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}], better in {p['a_better_tasks']}/{p['n_tasks']}, "
                  f"Wilcoxon p {p['wilcoxon_p']:.4f}, Holm {p['holm_p']:.4f}")
    for p in res["vs_claude_code"]:
        print(f"{p['assay']:5s} BA vs CC: {p['mean_a']:.3f} vs {p['mean_b']:.3f}, diff {p['mean_diff']:+.3f} "
              f"[{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}]" + (f", non-inferior: {p.get('noninferior')}" if 'noninferior' in p else ""))


if __name__ == "__main__":
    main()
