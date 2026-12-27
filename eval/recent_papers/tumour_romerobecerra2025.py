"""Tumour growth (benchanalyst/assays/survival.py: growth, mixed_model) on a recent paper's in vivo combination study:
the MAS98.06 ER-positive breast cancer patient-derived xenograft (PDX) treated with fulvestrant, trastuzumab and growth
factor ligands, alone and in pairs (9 groups, 52 mice, caliper volumes for 28 days).

Paper: Romero-Becerra R, Zhao Z, Nebdal D, Muller E, Bergholtz H, Norum JH, Aittokallio T. "Improved analysis of in vivo
drug combination experiments with a comprehensive statistical framework and web-tool." Nature Communications 16, 10151
(2025). DOI 10.1038/s41467-025-65218-9. The MAS98.06 experiments are the authors' own (Fig. 3).

Data: github.com/RafRomB/SynergyLMM_manuscript (code and data to reproduce the paper; Zenodo 10.5281/zenodo.17251199),
commit fa7c61e0aa1e, data/Fig3/MAS98_06.csv (387 rows: mouse, treatment, total tumour volume in mm3 = sum of the
bilateral tumours, day 0-28). No licence file in the repository: used for validation only, not redistributed.

Reference: the paper's linear mixed model estimates of the exponential tumour growth rate per group (SynergyLMM
lmmModel: log(V/V0) ~ 0 + Time:Treatment, random slope per mouse, varIdent weights per mouse, time_end = 28,
min_observations = 3), saved by the authors as data/Fig6/*_model_estimates.csv (the values behind Fig. 6 / Fig. 3c),
each with its standard error. Each 2x2 sub-experiment was fitted separately; a group's reference is taken from the fit
in which it appears with the combination named in the paper's Fig. 3c (Ctrl, Her, Trast, Her_Trast from Her_Trast;
Fulv, Her_Fulv from Her_Fulv; EGF, EGF_Fulv from EGF_Fulv; Fulv_Trast from Fulv_Trast). The Ctrl estimate differs by
< 1% between fits.

What is compared: the 9 group growth rates (per day, natural-log volume). ok if |got - ref| <= 2 x the reference SE
(the model's own uncertainty; models differ in parameterisation: BioAnalyst fits log volume with group intercepts and a
random intercept and slope). accuracy = fraction of the 9 that are ok (missing = not ok). The per-animal log-linear
rates (mean per group) are written too and shown, not scored.

Not compared: the paper's synergy scores / combination indices (Bliss, HSA) - BioAnalyst has no in vivo synergy model.

Module run: SurvivalSession.load(volume_formula="given") / growth(until_day=28) / mixed_model(until_day=28,
control="Ctrl"), as the tools survival_load, tumour_growth and tumour_mixed_model compute.

Usage:
  .venv/bin/python eval/recent_papers/tumour_romerobecerra2025.py fetch|build|module
  .venv/bin/python eval/recent_papers/tumour_romerobecerra2025.py score RUN_DIR [--label NAME]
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

TASK = "tumour_romerobecerra2025"
PAPER = ("Romero-Becerra R, Zhao Z, Nebdal D, Muller E, Bergholtz H, Norum JH, Aittokallio T. Improved analysis of in "
         "vivo drug combination experiments with a comprehensive statistical framework and web-tool. Nat Commun 16, "
         "10151 (2025)")
DOI = "10.1038/s41467-025-65218-9"
BASE = "https://raw.githubusercontent.com/RafRomB/SynergyLMM_manuscript/fa7c61e0aa1e1550bbe8c075bd608c2a6dec90ff/data/"
DATA = "Fig3/MAS98_06.csv"
ESTIMATES = {"Her_Trast": "Fig6/MAS98.06_Her_Trast_model_estimates.csv",
             "Her_Fulv": "Fig6/MAS98.06_Her_Fulv_model_estimates.csv",
             "EGF_Fulv": "Fig6/MAS98.06_EGF_Fulv_model_estimates.csv",
             "Fulv_Trast": "Fig6/MAS98.06_Trast_Fulv_model_estimates.csv"}
FROM_FIT = {"Ctrl": "Her_Trast", "Her": "Her_Trast", "Trast": "Her_Trast", "Her_Trast": "Her_Trast",
            "Fulv": "Her_Fulv", "Her_Fulv": "Her_Fulv", "EGF": "EGF_Fulv", "EGF_Fulv": "EGF_Fulv",
            "Fulv_Trast": "Fulv_Trast"}
# the reference values as read from those files (checked against the downloaded files by `fetch`)
REF = {"Ctrl": (0.0346376761007892, 0.00897662512273947), "Her": (0.0480171044445524, 0.009641211861816),
       "Trast": (0.0197645518119236, 0.00949963271717994), "Her_Trast": (0.0185414915761276, 0.00923885204066513),
       "Fulv": (0.000669494860707353, 0.00885779160204164), "Her_Fulv": (0.0263368080362494, 0.00682881852815226),
       "EGF": (0.0293471458720034, 0.00773313410675631), "EGF_Fulv": (-0.0169003268759051, 0.00669810255194571),
       "Fulv_Trast": (0.000881759259044428, 0.00891942070221324)}
TOL_SE = 2.0

SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKS, MOD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"

SHEET = """# Tumour growth task: ER-positive breast cancer PDX, single agents and pairwise combinations

Female immunodeficient mice carrying the MAS98.06 ER-positive breast cancer patient-derived xenograft (tumours on both
flanks) were randomized to 9 groups when tumours were established (day 0 = start of treatment): `Ctrl` (NaCl vehicle),
single agents `Fulv` (fulvestrant), `Trast` (trastuzumab), `EGF`, `Her` (growth-factor ligands), and the pairs
`Her_Fulv`, `EGF_Fulv`, `Fulv_Trast`, `Her_Trast`. Tumours were measured with calipers two to three times a week until
day 28; some mice left the study early.

`tumour_volumes.csv`: one row per mouse and measurement day, columns `mouse`, `treatment`, `day`, `volume_mm3` (total
tumour volume of the mouse, both flanks summed, mm3).

Question: how fast do tumours grow in each group over days 0-28? Estimate the exponential growth rate of tumour volume
(slope of natural-log volume per day) per group with a linear mixed-effects model that accounts for repeated
measurements of each mouse, and compare each treatment with Ctrl. Also give the per-mouse growth rates.

Write:
- `growth_rates.csv` with columns `group,n_mice,rate_per_day,rate_diff_vs_ctrl,p_vs_ctrl,mean_animal_rate` (one row per
  group; `rate_per_day` the group's growth rate from the mixed model, natural log per day; `rate_diff_vs_ctrl` and
  `p_vs_ctrl` empty for Ctrl; `mean_animal_rate` the mean of the per-mouse log-linear rates);
- `animal_rates.csv` with columns `mouse,group,rate_per_day`.

Report the model, its assumptions, and anything in the data that affects the comparison.
"""


def _get(rel, dest):
    if not (dest.exists() and dest.stat().st_size):
        req = urllib.request.Request(BASE + rel, headers={"User-Agent": "Mozilla/5.0 (recent-paper validation)"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as out:
            shutil.copyfileobj(r, out)
    return dest


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    _get(DATA, RAW / "MAS98_06.csv")
    est = {}
    for fit, rel in ESTIMATES.items():
        est[fit] = pd.read_csv(_get(rel, RAW / Path(rel).name)).iloc[0]
    for g, (v, se) in REF.items():
        row = est[FROM_FIT[g]]
        assert abs(row[g if g in row else "Combination"] - v) < 1e-12 and abs(row["sd_" + (g if g in row else
                                                                                           "Combination")] - se) < 1e-12, g
    print("fetched; references match the model-estimate files")


def build():
    if TASKS.exists():
        shutil.rmtree(TASKS)
    TASKS.mkdir(parents=True)
    d = pd.read_csv(RAW / "MAS98_06.csv")
    out = pd.DataFrame({"mouse": d["MouseID"], "treatment": d["Treatment"], "day": d["Day"],
                        "volume_mm3": d["TumVol"].round(3)})
    out.to_csv(TASKS / "tumour_volumes.csv", index=False)
    (TASKS / "task.md").write_text(SHEET)
    print("task folder", TASKS, out.shape, out.groupby("treatment").mouse.nunique().to_dict())


def module(out=MOD):
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.survival import SurvivalSession
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    store = ArtifactStore(out / "store")
    s = SurvivalSession(store)
    s.load(_paths=[TASKS / "tumour_volumes.csv"], volume_formula="given",
           columns={"animal": "mouse", "group": "treatment", "day": "day", "volume": "volume_mm3"})
    gr = s.growth(until_day=28)
    mm = s.mixed_model(until_day=28, control="Ctrl")
    from benchanalyst.assays.survival import _read_art
    rates = _read_art(store, "tumour/growth/rates")
    rates[["animal", "group", "rate"]].rename(columns={"animal": "mouse", "rate": "rate_per_day"}) \
        .to_csv(out / "animal_rates.csv", index=False)
    ctrl = mm["control"]
    rows = [{"group": ctrl, "rate_per_day": mm["control_log_growth_rate"], "rate_diff_vs_ctrl": None, "p_vs_ctrl": None}]
    for g in mm["groups"]:
        rows.append({"group": g["group"], "rate_per_day": mm["control_log_growth_rate"] + g["rate_diff"],
                     "rate_diff_vs_ctrl": g["rate_diff"], "p_vs_ctrl": g["p"]})
    df = pd.DataFrame(rows)
    per = gr["growth_rates"]["per_group"]
    df["n_mice"] = df["group"].map(lambda g: per.get(g, {}).get("n"))
    df["mean_animal_rate"] = df["group"].map(lambda g: per.get(g, {}).get("mean"))
    df[["group", "n_mice", "rate_per_day", "rate_diff_vs_ctrl", "p_vs_ctrl", "mean_animal_rate"]] \
        .to_csv(out / "growth_rates.csv", index=False)
    (out / "module_notes.json").write_text(json.dumps({"mixed_model": {k: v for k, v in mm.items() if k != "groups"},
                                                       "findings": [f"{f.code}: {f.message[:300]}" for f in s.findings],
                                                       "dropouts": gr.get("dropouts")}, indent=1, default=str))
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
        v = float(str(x).strip())
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def score(run, label="run"):
    run = Path(run)
    d = _read(run, "growth_rates.csv")
    got, animal = {}, {}
    if d is not None and len(d):
        cols = {c.lower(): c for c in d.columns}
        gc, rc, ac = cols.get("group"), cols.get("rate_per_day"), cols.get("mean_animal_rate")
        for _, r in d.iterrows():
            g = str(r[gc]).strip() if gc else None
            key = next((k for k in REF if g and k.lower() == g.lower().replace("+", "_").replace(" ", "")), None)
            if key and rc:
                got[key] = _num(r[rc])
                animal[key] = _num(r[ac]) if ac else None
    q = []
    for g, (v, se) in REF.items():
        x = got.get(g)
        diff = None if x is None else x - v
        q.append({"quantity": f"exponential growth rate (ln volume / day), {g}", "reference": v, "reference_se": se,
                  "got": x, "diff": diff, "diff_in_se": None if x is None else diff / se,
                  "ok": x is not None and abs(diff) <= TOL_SE * se,
                  "source": f"SynergyLMM_manuscript data/{ESTIMATES[FROM_FIT[g]]} (Fig. 6 / Fig. 3c fit {FROM_FIT[g]})",
                  "info_mean_animal_rate": animal.get(g)})
    acc = sum(x["ok"] for x in q) / len(q)
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025, "assay": "in vivo tumour growth", "label": label,
           "accuracy": round(acc, 4), "quantities": q,
           "notes": ("Reference = SynergyLMM's mixed model on log relative volume (no intercept, random slope, per-mouse "
                     "variance weights), fitted per 2x2 sub-experiment; tolerance 2 reference SEs. Synergy scores are "
                     "not compared (no BioAnalyst equivalent).")}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("task", "label", "accuracy")}, indent=1))
    for x in q:
        print(f"  {'OK ' if x['ok'] else 'BAD'} {x['quantity']}: ref {x['reference']:.5f} (SE {x['reference_se']:.5f}) "
              f"got {'-' if x['got'] is None else round(x['got'], 5)}  animal-mean {x['info_mean_animal_rate']}")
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
