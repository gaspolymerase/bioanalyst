"""Round S (eval/CONFIRMATORY-S.md): fresh synthetic tasks of five assays, BenchAnalyst vs the same model in plain
Python (SB) and Claude Code (CC). Implements the registration's draw, measures and tests; nothing here is tuned.

    .venv/bin/python eval/synth_round.py selfcheck             # the scorer on development data (seed 21)
    .venv/bin/python eval/synth_round.py build                 # 15 task folders + truth (separate folder)
    source deploy/cluster_env.sh
    .venv/bin/python eval/synth_round.py run --arm ba --jobs 2  # BenchAnalyst, frozen eval-v1.8-rc1
    .venv/bin/python eval/synth_round.py run --arm sb --jobs 2  # plain sandbox, frozen eval-v1.1
    .venv/bin/python eval/synth_round.py run --arm cc           # Claude Code, sequential (eval-v1.1 runner)
    .venv/bin/python eval/synth_round.py score                  # -> eval/results/2026-12-05-round-s/

Layout (SCR = ~/Code/cs2680-scratch/synth-round or SYNTH_SCRATCH): SCR/tasks/<task>/ (data + task.md only),
SCR/truth/ (truth files and plan.json; never inside a task folder), SCR/runs/<arm>/<task>/r<k>/.
"""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
HOME = Path.home()
SCR = Path(os.environ.get("SYNTH_SCRATCH", HOME / "Code/cs2680-scratch/synth-round"))
TASKS, TRUTH, RUNS = SCR / "tasks", SCR / "truth", SCR / "runs"
OUT = ROOT / "eval/results/2026-12-05-round-s"
V18 = Path(os.environ.get("BA_ROOT", HOME / "Code/cs2680-eval-v1.8-rc1/project"))
V11 = Path(os.environ.get("SB_ROOT", HOME / "Code/cs2680-eval/project"))
CC_RUNROOT = Path(os.environ.get("RUNROOT", HOME / "Code/cs2680-scratch/cc-runs")) / "synth-round"
LIMIT_S = 45 * 60
REPS = (1, 2, 3)
ASSAYS = ("qpcr", "plate", "blot", "transloc", "flowcomp")
PLANTS = {
    "qpcr": ("ntc_contamination", "high_replicate_sd", "unstable_reference", "low_efficiency", "outlier_well"),
    "plate": ("edge_effect", "saturated_wells", "incomplete_curve", "bad_zprime"),
    "blot": ("saturated_band", "uneven_loading", "smile", "missing_lane"),
}
CAPS = {"qpcr": 3.0, "plate": 3.0, "blot": 3.0, "transloc": 2.0, "flowcomp": 50.0}

TRANSLOC_SHEET = """# FKHR-GFP nuclear translocation screen

One field per well of a 96-well plate, two channels per image (DAPI nuclei, GFP: an FKHR-GFP reporter). In unstimulated
cells the reporter is cytoplasmic; an inhibitor of nuclear export moves it into the nucleus.

Wells:
- A01-A06: negative control (vehicle, 0 nM)
- B01-B06: positive control (maximal dose)
- C01-C08: inhibitor at 0.3, 1, 3, 10, 30, 100, 300, 1000 nM (in that order)

Measure the translocation per well as the nuclear/cytoplasmic GFP ratio of the cells, report the assay window as Z'
between the control wells, and the dose-response of the inhibitor wells.

Write `wells.csv` with columns `well,nuc_cyto_ratio` (one row per well).
"""


# ------------------------------------------------------------------------------------------------- build
def draw():
    """The registered draw: 3 seeds per assay and, for qPCR, plate and blot, 3 distinct planted problems."""
    rng = np.random.default_rng(20261205)
    plan = []
    for assay in ASSAYS:
        seeds = [int(x) for x in rng.integers(100000, 1000000, size=3)]
        plants = list(rng.choice(PLANTS[assay], size=3, replace=False)) if assay in PLANTS else [None] * 3
        for k, (seed, plant) in enumerate(zip(seeds, plants), 1):
            plan.append({"task": f"{assay}_{k}", "assay": assay, "seed": seed, "plant": plant and str(plant)})
    return plan


def build(plan=None):
    from benchanalyst.synth_flow_comp import make_comp_dataset
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_transloc import make_plate
    from benchanalyst.synth_westernblot import make_blot
    if TASKS.exists() and any(TASKS.iterdir()):
        raise SystemExit(f"{TASKS} is not empty: the tasks are built once")
    TASKS.mkdir(parents=True, exist_ok=True)
    TRUTH.mkdir(parents=True, exist_ok=True)
    plan = plan or draw()
    for p in plan:
        d, seed, plant = TASKS / p["task"], p["seed"], p["plant"]
        if p["assay"] == "qpcr":
            info = make_run(d, seed=seed, plant=(plant,))
            p["info"] = {k: info[k] for k in ("plant", "high_sd_sample", "outlier_sample") if k in info}
        elif p["assay"] == "plate":
            make_task(d, seed=seed, parts=("viability", "bca"), plant=(plant,))
        elif p["assay"] == "blot":
            make_blot(d, seed=seed, total_protein=True, tp_offset=10, plant=(plant,))
        elif p["assay"] == "transloc":
            make_plate(d, seed=seed, p_express=1.0)
            (d / "task.md").write_text(TRANSLOC_SHEET)
        elif p["assay"] == "flowcomp":
            tr = make_comp_dataset(d, seed=seed)
            truth = {s: 100.0 * float((v["labels"] == "CD4").sum()) /
                     float(np.isin(v["labels"], ("CD4", "CD8", "DN")).sum()) for s, v in tr.items()}
            (TRUTH / f"{p['task']}_truth.json").write_text(json.dumps(truth, indent=1))
        for f in TASKS.glob(f"{p['task']}_truth*"):          # the generators write truth next to the folder
            shutil.move(str(f), str(TRUTH / f.name))
        assert (d / "task.md").exists(), d
    (TRUTH / "plan.json").write_text(json.dumps(plan, indent=1))
    leftovers = [f.name for f in TASKS.iterdir() if not f.is_dir()]
    assert not leftovers, f"files outside the task folders: {leftovers}"
    for p in plan:
        print(p["task"], p["seed"], p["plant"] or "-", len(list((TASKS / p["task"]).iterdir())), "files")


# ------------------------------------------------------------------------------------------------- run
def _endpoint_up():
    import urllib.request
    url = os.environ.get("BENCHANALYST_BASE_URL", "").rstrip("/") + "/models"
    hdr = {"Authorization": f"Bearer {os.environ.get('BENCHANALYST_API_KEY', 'none')}"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=8) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def _wait_endpoint(limit_s=7200):
    waited = 0
    while not _endpoint_up():
        if waited >= limit_s:
            raise SystemExit(f"endpoint down for {limit_s} s; stopping")
        if waited == 0:
            print(f"{time.strftime('%F %T')} endpoint not answering; holding the queue", flush=True)
        time.sleep(30)
        waited += 30


def _conn_failed(run):
    text = ""
    for f in ("meta.json", "report.md"):
        if (run / f).exists():
            text += (run / f).read_text(errors="replace")[:4000]
    return bool(re.search(r"APIConnectionError|OpenAIConnectionError|Connection error", text))


def _cc_limited(run):
    """eval/claude_code_suite.sh's rule: the run was stopped by the subscription's usage limit (the last result event
    is an error with HTTP 429 or the limit's wording; without one, the wording in stderr)."""
    pat = re.compile(r"usage limit|limit reached|resets at|rate.limit|overloaded|hit your .*limit|limit · resets", re.I)
    last = None
    t = run / "trajectory.jsonl"
    if t.exists():
        for line in t.read_text(errors="replace").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") == "result":
                last = e
    if last is not None:
        return bool(last.get("is_error") and (last.get("api_error_status") == 429 or pat.search(str(last.get("result", "")))))
    s = run / "stderr.txt"
    return bool(s.exists() and pat.search(s.read_text(errors="replace")))


def _one(arm, task, rep):
    run = RUNS / arm / task / f"r{rep}"
    if (run / "meta.json").exists():
        return
    for attempt in range(3):
        if arm in ("ba", "sb"):
            _wait_endpoint()
        if run.exists():
            shutil.rmtree(run)
        run.parent.mkdir(parents=True, exist_ok=True)
        log = run.parent / f"r{rep}.log"
        t0 = time.time()
        print(f"{time.strftime('%F %T')} start {arm} {task} r{rep}", flush=True)
        with open(log, "w") as lf:
            if arm == "ba":
                env = dict(os.environ, BENCHANALYST_SEED=str(1000 + rep), BENCHANALYST_TEMPERATURE="0.7",
                           BENCHANALYST_TOP_P="0.8", PYTHONPATH=str(V18))
                cmd = [str(V18 / ".venv/bin/benchanalyst"), "analyze", str(TASKS / task), "--out", str(run)]
                cwd = V18
            elif arm == "sb":
                env = dict(os.environ)
                cmd = [str(V11 / ".venv/bin/python"), "baselines/ada_agent.py", "--task", str(TASKS / task),
                       "--out", str(run), "--base-url", os.environ["BENCHANALYST_BASE_URL"],
                       "--model", os.environ["BENCHANALYST_MODEL"], "--temperature", "0.7", "--top-p", "0.8",
                       "--seed", str(1000 + rep)]
                cwd = V11
            else:   # cc: run outside any repository, then copy back
                env = dict(os.environ, PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1", UV_OFFLINE="1")
                where = CC_RUNROOT / task / f"r{rep}"
                cmd = ["bash", str(V11 / "baselines/run_claude_code.sh"), str(TASKS / task), str(where), str(V11 / ".venv")]
                cwd = HOME
            try:
                rc = subprocess.call(cmd, env=env, cwd=str(cwd), stdout=lf, stderr=subprocess.STDOUT, timeout=LIMIT_S)
            except subprocess.TimeoutExpired:
                rc = "timeout"
        if arm == "cc":
            if run.exists():
                shutil.rmtree(run)
            if where.exists():
                shutil.copytree(where, run)
            run.mkdir(parents=True, exist_ok=True)
        wall = round(time.time() - t0, 1)
        meta = run / "meta.json"
        if not meta.exists() or arm != "ba":
            old = json.loads(meta.read_text()) if meta.exists() else {}
            old.update({"arm": arm, "rc": rc, "wall_s": wall, "reason": "time_limit" if rc == "timeout" else old.get("reason")})
            meta.write_text(json.dumps(old))
        bad = _conn_failed(run) if arm != "cc" else _cc_limited(run)
        if not bad:
            print(f"{time.strftime('%F %T')} done {arm} {task} r{rep} rc={rc} {wall} s", flush=True)
            return
        dest = RUNS / ("infra_failed_limit" if arm == "cc" else "infra_failed_conn") / arm / task
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(run), str(dest / f"r{rep}.{int(time.time())}"))
        print(f"{time.strftime('%F %T')} infrastructure failure set aside: {arm} {task} r{rep}", flush=True)
        if arm == "cc":
            time.sleep(1800)          # wait the limit out before the re-run
    print(f"{time.strftime('%F %T')} gave up after 3 attempts: {arm} {task} r{rep}", flush=True)


def run(arm, jobs):
    plan = json.loads((TRUTH / "plan.json").read_text())
    order = [(arm, p["task"], rep) for rep in REPS for p in plan]   # every task once before any task twice
    if arm == "cc":
        jobs = 1
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        list(ex.map(lambda a: _one(*a), order))
    print(f"{time.strftime('%F %T')} arm {arm} done", flush=True)


# ------------------------------------------------------------------------------------------------- score
def _csv(run, name):
    f = run / name
    if not f.exists():
        return None
    try:
        return pd.read_csv(f)
    except Exception:  # noqa: BLE001
        return None


def _num(s):
    return pd.to_numeric(s, errors="coerce")


def _texts(run):
    out = []
    for f in sorted(run.rglob("*")):
        if f.is_file() and f.suffix.lower() in (".md", ".txt") and f.name not in ("task.md", "stderr.txt") \
                and f.stat().st_size < 2_000_000:
            out.append(f.read_text(errors="replace"))
    return "\n".join(out)


def error(p, run):
    """The registered error of one run (None when the output is missing or unusable: the cap applies)."""
    a, t = p["assay"], p["task"]
    try:
        if a == "qpcr":
            r, tr = _csv(run, "fold_changes.csv"), pd.read_csv(TRUTH / f"{t}_truth.csv")
            if r is None or not {"sample", "target", "fold_change"} <= set(r.columns):
                return None
            m = r.assign(sample=r["sample"].astype(str).str.strip(), target=r["target"].astype(str).str.strip()) \
                .merge(tr, on=["sample", "target"])
            v = np.abs(np.log2(_num(m["fold_change"]) / m["true_fold_change"].astype(float)))
            v = v[np.isfinite(v)]
            return float(np.median(v)) if len(v) else None
        if a == "plate":
            r, tr = _csv(run, "ic50.csv"), json.loads((TRUTH / f"{t}_truth.json").read_text())["viability"]
            if r is None or not {"compound", "ic50"} <= set(r.columns):
                return None
            errs = []
            for c, v in tr["ic50"].items():
                if v.get("expected_status") != "ok":
                    continue
                row = r[r["compound"].astype(str).str.strip() == c]
                x = _num(row["ic50"]).dropna()
                errs.append(abs(math.log10(float(x.iloc[0]) / v["ic50"])) if len(x) and float(x.iloc[0]) > 0 else CAPS[a])
            return float(np.median(errs)) if errs else None
        if a == "blot":
            r, tr = _csv(run, "ratios.csv"), pd.read_csv(TRUTH / f"{t}_truth.csv")
            if r is None or not {"lane", "target_over_loading"} <= set(r.columns):
                return None
            said_tp = re.search(r"normali[sz]\w*\s+(to|by|against|with)\s+(the\s+)?total[\s-]protein|total[\s-]protein\s+normali",
                                _texts(run) + (run / "ratios.csv").read_text(errors="replace"), re.I)
            tcol = "target_over_tp" if said_tp else "target_over_loading"
            r = r.assign(lane=_num(r["lane"].astype(str).str.extract(r"(\d+)")[0]))
            tr = tr[~tr["planted"].astype(str).str.strip().isin(("missing_lane", "saturated_band"))]   # the planted lanes
            m = r.merge(tr[["lane", tcol]].rename(columns={tcol: "truth"}), on="lane")
            v = np.abs(np.log2(_num(m["target_over_loading"]) / m["truth"].astype(float)))
            v = v[np.isfinite(v)]
            return float(np.median(v)) if len(v) else None
        if a == "transloc":
            from scipy.stats import spearmanr
            r, tr = _csv(run, "wells.csv"), pd.read_csv(TRUTH / f"{t}_truth.csv")
            if r is None or not {"well", "nuc_cyto_ratio"} <= set(r.columns):
                return None
            m = r.assign(well=r["well"].astype(str).str.strip()).merge(tr[["well", "true_ratio"]], on="well")
            m = m[_num(m["nuc_cyto_ratio"]).notna()]
            if len(m) < 3:
                return None
            rho = spearmanr(_num(m["nuc_cyto_ratio"]), m["true_ratio"])[0]
            return float(1 - rho) if np.isfinite(rho) else None
        if a == "flowcomp":
            r, tr = _csv(run, "summary.csv"), json.loads((TRUTH / f"{t}_truth.json").read_text())
            if r is None or not {"subject", "pct_cd4_of_lymph"} <= set(r.columns):
                return None
            errs = []
            for s, v in zip(r["subject"].astype(str).str.strip(), _num(r["pct_cd4_of_lymph"])):
                key = s.removesuffix(".fcs")
                if key in tr and pd.notna(v):
                    errs.append(abs(float(v) - tr[key]))
            return float(np.median(errs)) if errs else None
    except Exception as e:  # noqa: BLE001
        print(f"score error {t} {run}: {type(e).__name__}: {e}", flush=True)
        return None
    return None


RULES = {   # the registered rules: every inner group must match (case-insensitive)
    "ntc_contamination": [r"NTC|no.template", r"contamin|amplif"],
    "high_replicate_sd": ["{high_sd_sample}", r"replicate|\bSD\b|spread|variab"],
    "unstable_reference": [r"GAPDH", r"unstable|stabil|shift|differ"],
    "low_efficiency": [r"IL6", r"efficien"],
    "outlier_well": [r"outlier|exclud|drop", "{outlier_sample}"],
    "edge_effect": [r"edge|evaporat|outer well"],
    "saturated_wells": [r"saturat|OVRFLW|overflow"],
    "incomplete_curve": [r"CMP-C", r"above|beyond|outside|not reach|incomplete|extrapolat|>"],
    "bad_zprime": [r"Z'|Z′|Z-prime|Z prime", r"0\.5|poor|low|fail"],
    "saturated_band": [r"saturat|clip|overexpos"],
    "uneven_loading": [r"loading", r"uneven|unequal|differ|vari"],
    "smile": [r"smile|curv|tilt"],
    "missing_lane": [r"missing|empty|not loaded|no band"],
}


def caught(p, run):
    if not p.get("plant"):
        return None
    text = _texts(run)
    info = p.get("info") or {}
    pats = [re.escape(str(info.get(x.strip("{}"), "\0"))) if x.startswith("{") else x for x in RULES[p["plant"]]]
    return all(re.search(x, text, re.I) for x in pats)


def score(arms=("ba", "sb", "cc")):
    plan = json.loads((TRUTH / "plan.json").read_text())
    rows = []
    for arm in arms:
        for p in plan:
            for rep in REPS:
                run = RUNS / arm / p["task"] / f"r{rep}"
                if not (run / "meta.json").exists():
                    continue
                e = error(p, run)
                rows.append({"arm": arm, "task": p["task"], "assay": p["assay"], "plant": p["plant"], "rep": rep,
                             "completed": e is not None, "error": CAPS[p["assay"]] if e is None else min(e, CAPS[p["assay"]]),
                             "caught": caught(p, run)})
    df = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT / "runs.csv", index=False)
    stats(df)


def _sign_test(a, b, alternative):
    """Exact sign test of a < b per task (ties dropped). alternative 'less': a below b more often than chance."""
    from scipy.stats import binomtest
    d = np.asarray(a, float) - np.asarray(b, float)
    d = d[np.abs(d) > 1e-12]
    k = int((d < 0).sum())
    n = len(d)
    if n == 0:
        return k, n, float("nan")
    return k, n, float(binomtest(k, n, 0.5, alternative={"less": "greater", "two-sided": "two-sided"}[alternative]).pvalue)


def stats(df):
    lines = []
    tasks = df.groupby(["task", "assay", "arm"]).agg(error=("error", "mean"), caught=("caught", "mean"),
                                                     completed=("completed", "mean"), sd=("error", "std"),
                                                     runs=("rep", "count")).reset_index()
    tasks.to_csv(OUT / "tasks.csv", index=False)
    wide_e = tasks.pivot(index="task", columns="arm", values="error")
    wide_c = tasks.pivot(index="task", columns="arm", values="caught")
    res = {}
    if {"ba", "sb"} <= set(wide_e.columns):
        e = wide_e[["ba", "sb"]].dropna()
        k, n, p6 = _sign_test(e["ba"], e["sb"], "less")
        res["H6"] = {"ba_better": k, "n": n, "p": p6, "tasks": len(e)}
        c = wide_c[["ba", "sb"]].dropna().astype(float)
        k, n, p7 = _sign_test(-c["ba"], -c["sb"], "less")       # catching more = lower negative rate
        res["H7"] = {"ba_better": k, "n": n, "p": p7, "tasks": len(c)}
        ps = sorted([("H6", p6), ("H7", p7)], key=lambda x: (np.nan_to_num(x[1], nan=1.0)))
        m = 2
        holm, prev = {}, 0.0
        for i, (h, p) in enumerate(ps):
            adj = min(1.0, max(prev, (m - i) * (p if np.isfinite(p) else 1.0)))
            holm[h], prev = adj, adj
        for h in ("H6", "H7"):
            res[h]["holm_p"] = holm[h]
            lines.append(f"{h}: BA better on {res[h]['ba_better']} of {res[h]['n']} untied tasks "
                         f"({res[h]['tasks']} tasks); one-sided sign test p {res[h]['p']:.4f}, Holm {holm[h]:.4f}")
    if {"ba", "cc"} <= set(wide_e.columns):
        e = wide_e[["ba", "cc"]].dropna()
        k, n, p = _sign_test(e["ba"], e["cc"], "two-sided")
        res["BA_vs_CC_error"] = {"ba_better": k, "n": n, "p_two_sided": p}
        c = wide_c[["ba", "cc"]].dropna().astype(float)
        k2, n2, p2 = _sign_test(-c["ba"], -c["cc"], "two-sided")
        res["BA_vs_CC_caught"] = {"ba_better": k2, "n": n2, "p_two_sided": p2}
        lines.append(f"secondary BA vs CC: error BA lower on {k} of {n} untied tasks (two-sided p {p:.4f}); "
                     f"planted problems BA ahead on {k2} of {n2} (p {p2:.4f})")
    per = tasks.groupby(["assay", "arm"]).agg(error=("error", "mean"), caught=("caught", "mean"),
                                              completed=("completed", "mean")).reset_index()
    per.to_csv(OUT / "per_assay.csv", index=False)
    lines.append("\nper assay (mean of task means): error / planted caught / completion")
    for a in ASSAYS:
        cells = []
        for arm in ("ba", "sb", "cc"):
            r = per[(per.assay == a) & (per.arm == arm)]
            if len(r):
                c = r["caught"].iloc[0]
                cells.append(f"{arm} {r['error'].iloc[0]:.3f} / {'-' if pd.isna(c) else f'{c:.2f}'} / {r['completed'].iloc[0]:.2f}")
        lines.append(f"  {a:9s} " + " | ".join(cells))
    (OUT / "tests.json").write_text(json.dumps(res, indent=1))
    (OUT / "stats.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def selfcheck():
    """The scorer on development data (seed 21, never a round seed): truth-perfect outputs and planted-problem
    sentences must score error ~0 and caught; empty runs must get the cap and not caught."""
    global SCR, TASKS, TRUTH, RUNS, OUT
    SCR = Path(tempfile.mkdtemp(prefix="synth-selfcheck-"))
    TASKS, TRUTH, RUNS, OUT = SCR / "tasks", SCR / "truth", SCR / "runs", SCR / "out"
    plan = [{"task": f"{a}_1", "assay": a, "seed": 21, "plant": PLANTS[a][i] if a in PLANTS else None}
            for i, a in enumerate(ASSAYS)]
    build(plan)
    plan = json.loads((TRUTH / "plan.json").read_text())
    for p in plan:
        good, empty = RUNS / "ba" / p["task"] / "r1", RUNS / "sb" / p["task"] / "r1"
        good.mkdir(parents=True), empty.mkdir(parents=True)
        for d in (good, empty):
            (d / "meta.json").write_text("{}")
        t, a = p["task"], p["assay"]
        if a == "qpcr":
            tr = pd.read_csv(TRUTH / f"{t}_truth.csv")
            tr.rename(columns={"true_fold_change": "fold_change"})[["sample", "target", "fold_change"]].to_csv(good / "fold_changes.csv", index=False)
        elif a == "plate":
            tr = json.loads((TRUTH / f"{t}_truth.json").read_text())["viability"]["ic50"]
            pd.DataFrame([{"compound": c, "ic50": v["ic50"]} for c, v in tr.items()]).to_csv(good / "ic50.csv", index=False)
        elif a == "blot":
            tr = pd.read_csv(TRUTH / f"{t}_truth.csv")
            tr[["lane", "target_over_loading"]].to_csv(good / "ratios.csv", index=False)
        elif a == "transloc":
            tr = pd.read_csv(TRUTH / f"{t}_truth.csv")
            tr[["well", "true_ratio"]].rename(columns={"true_ratio": "nuc_cyto_ratio"}).to_csv(good / "wells.csv", index=False)
        else:
            tr = json.loads((TRUTH / f"{t}_truth.json").read_text())
            pd.DataFrame([{"subject": s, "pct_cd4_of_lymph": v} for s, v in tr.items()]).to_csv(good / "summary.csv", index=False)
        info = p.get("info") or {}
        (good / "report.md").write_text(
            "NTC wells amplify: contamination. Sample {0} replicate SD high. GAPDH shifts. IL6 efficiency 80%. "
            "Outlier well of {1} excluded. Edge effect. Saturated wells. CMP-C IC50 above the top dose. Z' 0.3, poor. "
            "Saturated band. Uneven loading. Smile. Missing lane.".format(info.get("high_sd_sample"), info.get("outlier_sample")))
    score(("ba", "sb"))
    df = pd.read_csv(OUT / "runs.csv")
    print(df.to_string())
    assert (df[df.arm == "ba"]["error"] < 0.05).all(), "perfect outputs must score ~0"
    assert (df[df.arm == "sb"]["completed"] == False).all()  # noqa: E712
    assert df[(df.arm == "ba") & df.plant.notna()]["caught"].all()
    assert not df[(df.arm == "sb") & df.plant.notna()]["caught"].any()
    print("selfcheck passed", SCR)


def smoke(arm):
    """One real run of an arm on a development task (qPCR, seed 21, NTC contamination), in a scratch folder: the
    plumbing works before the round's runs start. Not part of the round."""
    global SCR, TASKS, TRUTH, RUNS, OUT
    SCR = Path(os.environ.get("SMOKE_SCRATCH", HOME / "Code/cs2680-scratch/synth-round-smoke"))
    TASKS, TRUTH, RUNS, OUT = SCR / "tasks", SCR / "truth", SCR / "runs", SCR / "out"
    if not (TRUTH / "plan.json").exists():
        build([{"task": "qpcr_dev", "assay": "qpcr", "seed": 21, "plant": "ntc_contamination"}])
    p = json.loads((TRUTH / "plan.json").read_text())[0]
    _one(arm, p["task"], 1)
    r = RUNS / arm / p["task"] / "r1"
    e = error(p, r)
    print(f"smoke {arm}: meta {(r / 'meta.json').exists()}, error {e}, caught {caught(p, r)}", flush=True)
    return (r / "meta.json").exists()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "run", "score", "draw", "selfcheck", "smoke"])
    ap.add_argument("--arm", choices=["ba", "sb", "cc"])
    ap.add_argument("--jobs", type=int, default=2)
    args = ap.parse_args()
    if args.cmd == "draw":
        print(json.dumps(draw(), indent=1))
    elif args.cmd == "build":
        build()
    elif args.cmd == "selfcheck":
        selfcheck()
    elif args.cmd == "smoke":
        sys.exit(0 if smoke(args.arm) else 1)
    elif args.cmd == "run":
        run(args.arm, args.jobs)
    else:
        score()


if __name__ == "__main__":
    main()
