"""HELD-OUT survival task: PFS and OS by age group in patients with solid tumours on checkpoint inhibitors (2025).

Paper:  Age-related divergence of circulating immune responses in patients with solid tumors treated with immune
        checkpoint inhibitors. Nature Communications 2025;16:3531 (PMC12012091, CC BY). DOI 10.1038/s41467-025-58512-z.
Data:   the paper's Source Data file (41467_2025_58512_MOESM7_ESM.xlsx on the PMC open-access bucket,
        pmc-oa-opendata.s3.amazonaws.com/PMC12012091.1/), sheet 'Fig 1': for Fig. 1B (progression-free survival) and
        Fig. 1C (overall survival) one row per patient with advanced/metastatic disease (n = 96: 44 young < 65 years,
        52 aged >= 65 years): group, number at risk, status (event / censored, deceased / censored), the authors'
        Kaplan-Meier estimate after that row and the time in months. The task folder gets group, time and status only
        (one file per endpoint; the sheet does not link a patient's PFS row to their OS row). The authors' KM column
        stays with the scorer.
Paper numbers (Results, first section): "we found no significant difference for progression free survival (PFS) and
  overall survival (OS) by age group (P = 0.1 and P = 0.46, respectively; Fig. 1B, C)" (log-rank, as in the figure).
  Medians and 6/12-month survival are read off the authors' own KM column in the source data (their estimate at the
  last row with time <= t; median = first time the estimate is <= 0.5, "not reached" when it stays above).

Compared (14 quantities):
  1. PFS log-rank p: P = 0.1 as printed, ok for 0.05 <= p < 0.15;
  2. OS log-rank p: within 0.03 of 0.46 (covers a different handling of ties; a different test can land elsewhere);
  3-4. PFS median per group: within 0.1 month of the authors' KM median;
  5-6. OS median per group: not reached (authors' KM stays above 0.5), ok when reported missing / not reached;
  7-14. KM survival at 6 and 12 months, PFS and OS, per group: within 0.02 of the authors' estimate.
Accuracy = fraction of the 14 ok; missing files or rows score 0.

Module run: SurvivalSession.load of each endpoint file as its own dataset (column roles given, as the module does not
take `age_group` as the group column by itself; event coding and time unit found by the module),
km(times=[6, 12], dataset="all"); medians, survival at 6/12 months and the log-rank p from the km result.

    PYTHONPATH=. .venv/bin/python eval/heldout/survival_ici_age_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, fetch_pmc, num, read_out, save  # noqa: E402

TASK = "survival_ici_age_2025"
PMCID = "PMC12012091.1"
XLSX = "41467_2025_58512_MOESM7_ESM.xlsx"
PAPER = ("Age-related divergence of circulating immune responses in patients with solid tumors treated with immune "
         "checkpoint inhibitors. Nat Commun 2025;16:3531")
DOI = "10.1038/s41467-025-58512-z"
RAW, TASKD, MODD = dirs(TASK)
GROUPS = ("Young", "Aged")
SRC_TXT = "Nat Commun 2025;16:3531, Results (Fig. 1B, C)"
SRC_TAB = "Source Data sheet 'Fig 1', authors' KM estimate column"


def fetch():
    fetch_pmc(PMCID, [XLSX, f"{PMCID}.txt"], RAW)
    print("fetched", RAW)


def parse():
    """{endpoint: DataFrame(group, at_risk, status, km, time, event)} from sheet 'Fig 1' (1B in columns A-E, 1C in
    H-L; a 'Young Group' block then an 'Aged Group' block, each under a header row starting with 'Group')."""
    v = pd.read_excel(RAW / XLSX, sheet_name="Fig 1", header=None)
    out = {}
    stop = next(i for i in range(1, len(v)) if str(v.iat[i, 0]).startswith("Fig 1"))     # panel 1D starts below
    for ep, c0, ev in (("PFS", 0, "event"), ("OS", 7, "deceased")):
        rows = []
        for i in range(stop):
            g = v.iat[i, c0]
            if g in GROUPS and pd.notna(v.iat[i, c0 + 4]):
                rows.append({"group": g, "at_risk": int(v.iat[i, c0 + 1]), "status": str(v.iat[i, c0 + 2]).strip(),
                             "km": float(v.iat[i, c0 + 3]), "time": float(v.iat[i, c0 + 4])})
        d = pd.DataFrame(rows)
        assert set(d.status) <= {ev, "censored"}, set(d.status)
        d["event"] = (d.status == ev).astype(int)
        out[ep] = d
    return out


def refs():
    """Authors' KM medians and survival at 6/12 months per endpoint and group."""
    r = {}
    for ep, d in parse().items():
        for g in GROUPS:
            s = d[d.group == g].sort_values("time", kind="stable")
            below = s[s.km <= 0.5]
            med = float(below.time.iloc[0]) if len(below) else None
            at = {}
            for t in (6, 12):
                prev = s[s.time <= t]
                at[t] = float(prev.km.iloc[-1]) if len(prev) else 1.0
            r[(ep, g)] = {"median": med, 6: at[6], 12: at[12], "n": len(s), "events": int(s.event.sum())}
    return r


def build():
    P = parse()
    assert {k: len(d) for k, d in P.items()} == {"PFS": 96, "OS": 96}
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    for ep, d in P.items():
        rng = np.random.default_rng(7 if ep == "PFS" else 11)       # row order of the sheet is sorted by time
        d = d.iloc[rng.permutation(len(d))].reset_index(drop=True)
        pd.DataFrame({"patient": [f"{ep[0]}{i + 1:03d}" for i in range(len(d))], "age_group": d.group,
                      "time_months": d.time.round(4), "status": d.status}).to_csv(TASKD / f"{ep.lower()}.csv",
                                                                                  index=False)
    (TASKD / "task.md").write_text("""# Checkpoint inhibitor outcomes by age group

A prospective observational cohort of patients with advanced or metastatic solid tumours treated with immune
checkpoint inhibitors (anti-PD-1/PD-L1, alone or with anti-CTLA-4) as standard of care at one centre, followed from
the baseline visit; follow-up was censored 6 months after the last patient was enrolled. Patients are grouped by age
at diagnosis: `Young` (< 65 years) and `Aged` (>= 65 years).

Files (exported separately from the clinical database; patient codes are not shared between them):
- `pfs.csv`: progression-free survival; `status` is `event` (progression or death) or `censored`;
- `os.csv`: overall survival; `status` is `deceased` or `censored`.
Columns: `patient`, `age_group`, `time_months` (from baseline), `status`.

Question: do progression-free and overall survival differ between the age groups?

Write:
- `km_summary.csv` with columns `endpoint,group,n,events,median_months,surv_6m,surv_12m` (endpoint PFS or OS;
  survival as a fraction; leave `median_months` empty when the median is not reached);
- `logrank.csv` with columns `endpoint,p_value,test`, one row per endpoint.
""")
    print("built", TASKD, sorted(p.name for p in TASKD.iterdir()))


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.survival import SurvivalSession
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    s = SurvivalSession(ArtifactStore(MODD / "_store"))
    colmap = {"animal": "patient", "group": "age_group", "time": "time_months", "event": "status"}
    descs = {ep: s.load(_paths=[TASKD / f"{ep.lower()}.csv"], dataset=ep, columns=colmap) for ep in ("PFS", "OS")}
    kms = s.km(times=[6, 12], dataset="all")["datasets"]
    srows, trows = [], []
    for ep in ("PFS", "OS"):
        km = kms[ep]
        for g in km["groups"]:
            at = {round(r["time"]): r for r in g.get("at", [])}
            srows.append({"endpoint": ep, "group": g["group"], "n": g["n"], "events": g["events"],
                          "median_months": g["median"], "surv_6m": at[6]["surv"] if 6 in at else None,
                          "surv_12m": at[12]["surv"] if 12 in at else None})
        trows.append({"endpoint": ep, "p_value": km["logrank"]["p"], "test": "log-rank"})
    pd.DataFrame(srows).to_csv(MODD / "km_summary.csv", index=False)
    pd.DataFrame(trows).to_csv(MODD / "logrank.csv", index=False)
    (MODD / "module_notes.json").write_text(json.dumps(
        {"load": {ep: {k: d.get(k) for k in ("coding", "time_unit", "subjects", "units_from")} if isinstance(d, dict)
                  else None for ep, d in descs.items()},
         "findings": [f"{f.code}: {f.message[:200]}" for f in s.all_findings()]}, indent=1, default=str))
    return score(MODD, "module")


def _norm(x):
    return str(x).strip().upper().replace(" ", "")


def score(run, label="run"):
    run = Path(run)
    R = refs()
    K, L = read_out(run, "km_summary.csv"), read_out(run, "logrank.csv")
    km, lr = {}, {}
    if K is not None:
        c = cols(K)
        for _, r in K.iterrows():
            g = _norm(r.get(c.get("group"), ""))
            g = "Young" if g.startswith("YOUNG") or g.startswith("<65") else ("Aged" if g.startswith("AGED")
                                                                                or g.startswith(">=65") else g)
            km[(_norm(r.get(c.get("endpoint"), "")), g)] = r
        ck = c
    if L is not None:
        c = cols(L)
        for _, r in L.iterrows():
            lr[_norm(r.get(c.get("endpoint"), ""))] = num(r.get(c.get("p_value") or c.get("p")))
    q = []
    p = lr.get("PFS")
    q.append({"quantity": "PFS log-rank p, Young vs Aged", "reference": "P = 0.1 (0.05 <= p < 0.15)", "got": p,
              "ok": p is not None and 0.05 <= p < 0.15, "source": SRC_TXT})
    p = lr.get("OS")
    q.append({"quantity": "OS log-rank p, Young vs Aged", "reference": "0.46 (+/- 0.03)", "got": p,
              "ok": p is not None and abs(p - 0.46) <= 0.03, "source": SRC_TXT})
    for ep in ("PFS", "OS"):
        for g in GROUPS:
            ref = R[(ep, g)]
            r = km.get((ep, g))
            raw = None if r is None else r.get(ck.get("median_months"))
            m = num(raw)
            if ref["median"] is None:
                txt = str(raw).strip().lower() if r is not None else None
                ok = r is not None and (m is None) and (txt in ("", "nan", "none", "na", "nr") or "not" in txt)
                q.append({"quantity": f"{ep} median, {g}", "reference": "not reached", "got": raw if r is not None
                          else None, "ok": ok, "source": SRC_TAB})
            else:
                q.append({"quantity": f"{ep} median (months), {g}", "reference": round(ref["median"], 3), "got": m,
                          "ok": m is not None and abs(m - ref["median"]) <= 0.1, "source": SRC_TAB})
    for ep in ("PFS", "OS"):
        for g in GROUPS:
            for t in (6, 12):
                ref = R[(ep, g)][t]
                r = km.get((ep, g))
                v = None if r is None else num(r.get(ck.get(f"surv_{t}m")))
                if v is not None and v > 1.5:
                    v = v / 100.0                                   # percent given
                q.append({"quantity": f"{ep} KM survival at {t} months, {g}", "reference": round(ref, 4), "got": v,
                          "ok": v is not None and abs(v - ref) <= 0.02, "source": SRC_TAB})
    acc = sum(x["ok"] for x in q) / len(q)
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025,
                              "assay": "survival (Kaplan-Meier, log-rank)", "label": label, "accuracy": round(acc, 4),
                              "quantities": q})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "score":
        score(a.run, a.label)
    else:
        {"fetch": fetch, "build": build, "module": module}[a.cmd]()


if __name__ == "__main__":
    main()
