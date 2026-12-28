"""Survival (benchanalyst/assays/survival.py, survival_stats.py) on a recent phase 3 trial: KEYNOTE-689, event-free
survival with perioperative pembrolizumab in resectable locally advanced head and neck squamous cell carcinoma.

Paper: Uppaluri R, Haddad RI, Tao Y, et al. "Neoadjuvant and Adjuvant Pembrolizumab in Locally Advanced Head and Neck
Cancer." N Engl J Med 2025;393:37-50. DOI 10.1056/NEJMoa2415434 (first interim analysis, median follow-up 38.3 months).

Data: reconstructed pseudo-individual patient data (Guyot algorithm via IPDfromKM, from the published Figure 1A-C
Kaplan-Meier curves and numbers at risk) in github.com/fjmuzjh-commits/KEYNOTE689-KM-data-derivation (commit
3d1f25b8c2c7), derived/reconstructed_pseudo_ipd.csv (153 kB; no licence file: used for validation only, not
redistributed in the repository). These are NOT the trial's patient records: sample sizes match the published risk
tables; event counts and survival are approximate.

The task folder gets one CSV per population (PD-L1 CPS >= 10, CPS >= 1, all participants): patient, arm
(pembrolizumab + standard care / standard care), efs_months, efs_event (1 = event, 0 = censored). OS is not included
(the paper's OS was immature and not reported with CIs in the abstract).

References (NEJM abstract; medians from the ESMO/AACR 2025 presentation as reported by The ASCO Post, April and June
2025, and Targeted Oncology; the NEJM page itself is not reachable from the sandbox):
  EFS HR (95% CI): CPS>=10 0.66 (0.49-0.88); CPS>=1 0.70 (0.55-0.89); all 0.73 (0.58-0.92)     [NEJM abstract]
  two-sided P: CPS>=10 0.004 (one-sided 0.00217); CPS>=1 0.003 (one-sided 0.0014); all 0.008 (one-sided 0.00411)
  36-month EFS, pembrolizumab vs standard care: CPS>=10 59.8% vs 45.9%; CPS>=1 58.2% vs 44.9%; all 57.6% vs 46.4%
                                                                                                [NEJM abstract]
  median EFS (months): CPS>=10 59.7 vs 26.9; all 51.8 vs 30.4                                   [ASCO Post 2025]
The paper's HRs come from a stratified Cox model and its P from a stratified log-rank test; the pseudo-IPD carry no
strata, so an unstratified analysis is all that can be done (part of the tolerance).

Tolerances (fixed before running the module, for reconstruction noise): HR |diff| <= 0.03; CI bounds |diff| <= 0.05;
P within a factor of 10^0.5 (|log10(got/ref)| <= 0.5); 36-month EFS |diff| <= 2.0 percentage points; median relative
error <= 10%. 22 quantities; accuracy = fraction ok (a missing file or row counts as not ok).

Module run: one SurvivalSession with the three populations as datasets (load dataset=<population>), then
km(times=[36]) / cox(covariates=["group"], reference standard care) with dataset="all", as the tools survival_load,
survival_km and survival_cox compute.

Usage:
  .venv/bin/python eval/recent_papers/survival_keynote689.py fetch|build|module
  .venv/bin/python eval/recent_papers/survival_keynote689.py score RUN_DIR [--label NAME]
"""

import argparse
import json
import math
import os
import shutil
import sys
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TASK = "survival_keynote689"
PAPER = ("Uppaluri R, Haddad RI, Tao Y, et al. Neoadjuvant and Adjuvant Pembrolizumab in Locally Advanced Head and "
         "Neck Cancer. N Engl J Med 2025;393:37-50")
DOI = "10.1056/NEJMoa2415434"
URL = ("https://raw.githubusercontent.com/fjmuzjh-commits/KEYNOTE689-KM-data-derivation/"
       "3d1f25b8c2c73dcb2c9f5185e811095afe00eac1/derived/reconstructed_pseudo_ipd.csv")
POPS = {"cps10": "CPS-10", "cps1": "CPS-1", "all": "Total population"}
ARMS = {"PSOC": "pembrolizumab + standard care", "SOC": "standard care"}
SRC_ABS = "NEJM 2025;393:37-50, abstract"
SRC_MED = "ASCO Post (Apr/Jun 2025) and Targeted Oncology reports of the trial's median EFS"
REF = {
    "cps10": {"hr": 0.66, "lo": 0.49, "hi": 0.88, "p": 0.004, "efs36": {"PSOC": 59.8, "SOC": 45.9},
              "median": {"PSOC": 59.7, "SOC": 26.9}},
    "cps1": {"hr": 0.70, "lo": 0.55, "hi": 0.89, "p": 0.003, "efs36": {"PSOC": 58.2, "SOC": 44.9}, "median": {}},
    "all": {"hr": 0.73, "lo": 0.58, "hi": 0.92, "p": 0.008, "efs36": {"PSOC": 57.6, "SOC": 46.4},
            "median": {"PSOC": 51.8, "SOC": 30.4}},
}
COLUMNS = {"animal": "patient", "group": "arm", "time": "efs_months", "event": "efs_event"}
TOL = {"hr": 0.03, "ci": 0.05, "logp": 0.5, "efs36": 2.0, "median_rel": 0.10}

SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKS, MOD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"

SHEET = """# Survival analysis task: event-free survival in a randomized phase 3 trial (head and neck cancer)

Patients with resectable, locally advanced head and neck squamous cell carcinoma were randomized 1:1 to perioperative
pembrolizumab plus standard care or to standard care alone (surgery and adjuvant (chemo)radiotherapy). The primary
endpoint is event-free survival (EFS: progression precluding surgery, unresectable disease, local or distant recurrence,
or death). EFS was analysed in three nested populations by tumour PD-L1 combined positive score (CPS): CPS >= 10,
CPS >= 1 and all participants.

One file per population, one row per patient (each file was prepared separately; patient numbers do not link files):
`efs_cps10.csv`, `efs_cps1.csv`, `efs_all.csv`, columns `patient`, `arm` (`pembrolizumab + standard care` or
`standard care`), `efs_months` (time to event or censoring, months from randomization), `efs_event` (1 = event,
0 = censored).

For each population: Kaplan-Meier EFS per arm (median with 95% CI, EFS rate at 36 months), the log-rank test, and the
hazard ratio of pembrolizumab + standard care vs standard care (standard care is the reference) from a Cox model with
its 95% CI. Check the proportional-hazards assumption.

Write:
- `efs_summary.csv` with columns `population,arm,n,events,median_months,median_ci_low,median_ci_high,efs_36m_pct`
  (population `cps10`, `cps1` or `all`; arm `pembrolizumab` or `standard care`; EFS at 36 months in percent);
- `efs_tests.csv` with columns `population,hr,hr_ci_low,hr_ci_high,logrank_p,ph_test_p` (one row per population; HR of
  pembrolizumab vs standard care; two-sided log-rank p).

Report anything in the data that limits the comparison.
"""


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    dest = RAW / "reconstructed_pseudo_ipd.csv"
    if not (dest.exists() and dest.stat().st_size):
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (recent-paper validation)"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as out:
            shutil.copyfileobj(r, out)
    print("fetched", dest, dest.stat().st_size)


def build():
    if TASKS.exists():
        shutil.rmtree(TASKS)
    TASKS.mkdir(parents=True)
    d = pd.read_csv(RAW / "reconstructed_pseudo_ipd.csv")
    d = d[d.endpoint == "EFS"]
    for pop, lab in POPS.items():
        s = d[d.group == lab].sample(frac=1.0, random_state=689).reset_index(drop=True)   # interleave the arms
        out = pd.DataFrame({"patient": [f"P{i + 1:04d}" for i in range(len(s))], "arm": s["arm"].map(ARMS),
                            "efs_months": s["time"].round(3), "efs_event": s["status"].astype(int)})
        out.to_csv(TASKS / f"efs_{pop}.csv", index=False)
        print(pop, len(out), out.groupby("arm").efs_event.agg(["size", "sum"]).to_dict())
    (TASKS / "task.md").write_text(SHEET)


def module(out=MOD):
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.survival import SurvivalSession
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    srows, trows, notes = [], [], {}
    # the three populations as datasets of one session ("all" names every dataset, so that one is all_participants)
    ds = {pop: ("all_participants" if pop == "all" else pop) for pop in POPS}
    s = SurvivalSession(ArtifactStore(out / "store"))
    # columns, time unit (months) and the control arm (standard care) are found by the module itself
    descs = {pop: s.load(_paths=[TASKS / f"efs_{pop}.csv"], dataset=ds[pop]) for pop in POPS}
    kms = s.km(times=[36], dataset="all")["datasets"]
    cxs = s.cox(covariates=["group"], dataset="all")["datasets"]
    by_ds = {}
    for f in s.all_findings():
        by_ds.setdefault(f.evidence.get("dataset"), []).append(f)
    for pop in POPS:
        desc, km, cx = descs[pop], kms[ds[pop]], cxs[ds[pop]]
        for g in km["groups"]:
            at = {round(r["time"]): r for r in g.get("at", [])}
            srows.append({"population": pop, "arm": "pembrolizumab" if g["group"].startswith("pembro") else g["group"],
                          "n": g["n"], "events": g["events"], "median_months": g["median"],
                          "median_ci_low": g["median_ci"][0], "median_ci_high": g["median_ci"][1],
                          "efs_36m_pct": 100 * at[36]["surv"] if 36 in at else None})
        term = cx["terms"][0]
        trows.append({"population": pop, "hr": term["hr"], "hr_ci_low": term["ci"][0], "hr_ci_high": term["ci"][1],
                      "logrank_p": km["logrank"]["p"], "ph_test_p": cx["proportional_hazards"]["global"]["p"]})
        notes[pop] = {"coding": desc.get("coding") if isinstance(desc, dict) else None, "cox_term": term["term"],
                      "time_unit": desc.get("time_unit"), "subjects": desc.get("subjects"),
                      "units_from": desc.get("units_from"), "reference": cx.get("reference"),
                      "findings": [f"{f.code}: {f.message[:200]}" for f in by_ds.get(ds[pop], [])]}
    pd.DataFrame(srows).to_csv(out / "efs_summary.csv", index=False)
    pd.DataFrame(trows).to_csv(out / "efs_tests.csv", index=False)
    (out / "module_notes.json").write_text(json.dumps(notes, indent=1, default=str))
    return out


# ------------------------------------------------------------------------------------------------ scoring
def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def _num(x):
    try:
        v = float(str(x).strip().rstrip("%"))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _pop(x):
    t = str(x).strip().lower().replace(" ", "").replace("≥", "").replace(">=", "")
    if "10" in t:
        return "cps10"
    if "cps1" in t or t in ("1", "cps>=1"):
        return "cps1"
    if t.startswith("all") or "total" in t or "itt" in t:
        return "all"
    return None


def _arm(x):
    t = str(x).strip().lower()
    return "PSOC" if ("pembro" in t or "psoc" in t) else ("SOC" if ("standard" in t or t == "soc") else None)


def score(run, label="run"):
    run = Path(run)
    q = []
    summ, tests = _read(run, "efs_summary.csv"), _read(run, "efs_tests.csv")
    S, T = {}, {}
    if summ is not None:
        cols = {c.lower(): c for c in summ.columns}
        for _, r in summ.iterrows():
            p, a = _pop(r.get(cols.get("population"))), _arm(r.get(cols.get("arm")))
            if p and a:
                S[(p, a)] = {k: _num(r.get(cols.get(k))) for k in ("median_months", "efs_36m_pct")}
    if tests is not None:
        cols = {c.lower(): c for c in tests.columns}
        for _, r in tests.iterrows():
            p = _pop(r.get(cols.get("population")))
            if p:
                T[p] = {k: _num(r.get(cols.get(k))) for k in ("hr", "hr_ci_low", "hr_ci_high", "logrank_p")}

    def add(quantity, ref, got, ok_fn, source, kind):
        d = None if got is None else got - ref
        row = {"quantity": quantity, "reference": ref, "got": got, "source": source}
        if kind == "rel":
            row["rel_err"] = None if got is None else d / ref
        elif kind == "log":
            row["log10_ratio"] = None if (got is None or got <= 0) else math.log10(got / ref)
        else:
            row["diff"] = d
        row["ok"] = bool(got is not None and ok_fn(got))
        q.append(row)

    for p, R in REF.items():
        t = T.get(p, {})
        add(f"{p}: EFS HR", R["hr"], t.get("hr"), lambda g, r=R["hr"]: abs(g - r) <= TOL["hr"], SRC_ABS, "diff")
        add(f"{p}: HR 95% CI low", R["lo"], t.get("hr_ci_low"), lambda g, r=R["lo"]: abs(g - r) <= TOL["ci"], SRC_ABS,
            "diff")
        add(f"{p}: HR 95% CI high", R["hi"], t.get("hr_ci_high"), lambda g, r=R["hi"]: abs(g - r) <= TOL["ci"],
            SRC_ABS, "diff")
        add(f"{p}: two-sided log-rank P", R["p"], t.get("logrank_p"),
            lambda g, r=R["p"]: g > 0 and abs(math.log10(g / r)) <= TOL["logp"], SRC_ABS + " (stratified test)", "log")
        for a, v in R["efs36"].items():
            g = S.get((p, a), {}).get("efs_36m_pct")
            if g is not None and g <= 1.0:
                g *= 100
            add(f"{p}: 36-month EFS %, {ARMS[a]}", v, g, lambda g, r=v: abs(g - r) <= TOL["efs36"], SRC_ABS, "diff")
        for a, v in R["median"].items():
            g = S.get((p, a), {}).get("median_months")
            add(f"{p}: median EFS months, {ARMS[a]}", v, g, lambda g, r=v: abs(g - r) / r <= TOL["median_rel"],
                SRC_MED, "rel")
    acc = sum(x["ok"] for x in q) / len(q)
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025, "assay": "survival (Kaplan-Meier, log-rank, Cox)",
           "label": label, "accuracy": round(acc, 4), "quantities": q,
           "notes": ("Data are reconstructed pseudo-IPD from the published KM curves (not patient records); the paper's "
                     "HR/P are stratified, the pseudo-IPD have no strata. An agreement therefore tests that the module "
                     "reproduces the published analysis to within reconstruction error, not exact arithmetic.")}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("task", "label", "accuracy")}, indent=1))
    for x in q:
        print(f"  {'OK ' if x['ok'] else 'BAD'} {x['quantity']}: ref {x['reference']} got "
              f"{'-' if x['got'] is None else round(x['got'], 4)}")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        score(module(), "module")
    else:
        score(a.run, a.label)


if __name__ == "__main__":
    main()
