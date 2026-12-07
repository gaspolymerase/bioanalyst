"""Synthetic in vivo studies with known truth and planted problems, for tests and the demo.

    make_study(folder, seed=0, plant=(), ...) -> truth     tumour growth (caliper L x W, body weight) + survival table
    make_survival_table(folder, seed=0, plant=(), ...) -> truth     one row per animal (time, status, group)

Tumours grow exponentially from about 120 mm³ on day 0 (randomisation) at a per-group rate with animal-to-animal
spread; calipers twice a week give the length (the longer diameter) and width with 4% noise. An animal reaching the
humane endpoint volume is removed that day (event, reason "humane endpoint: tumour volume"); animals alive at the end
of the study are censored ("end of study").

Planted problems (plant=...):
  backwards_censoring  the survival table's status is inverted (1 = censored)
  unequal_start        the last group starts at ~1.8x the others' volume (a failed randomisation)
  duplicate_id         one animal's row appears twice in the survival table, with another time
  after_death          measurements recorded for one animal after its removal day
  weight_loss          one animal of the last group loses ~25% body weight
  few_animals          the last group keeps only 3 animals
  followup             the last group is censored at day 21 (moved to another study)
  r_coding             status coded 1/2 (2 = event) as R's lung data
  status_words         status written as dead / alive
"""

import math
from pathlib import Path

import numpy as np
import pandas as pd

DAYS = (0, 3, 7, 10, 14, 17, 21, 24, 28, 31, 35, 38, 42)
RATES = {"vehicle": 0.11, "drug_A": 0.075, "drug_B": 0.058}

SHEET = """# MC38 efficacy study: vehicle vs drug A vs drug B

Subcutaneous MC38 tumours in female C57BL/6 mice (8-10 weeks old). Mice were randomised to three groups ({groups})
when tumours reached about 120 mm³ (day 0) and dosed daily by oral gavage (drug A and drug B, 30 mg/kg; vehicle).
Tumours were measured twice a week with calipers (length and width, mm); volume = L × W² / 2. Body weight was recorded
at each measurement.

Humane endpoint: tumour volume above {endpoint:g} mm³ or more than 20% body-weight loss. Primary endpoint: time to the
humane endpoint (survival); secondary: tumour growth inhibition on day 14.

Files: `measurements.csv` (one row per mouse and day), `survival.csv` (one row per mouse: time in days, status
1 = event, 0 = censored, reason for removal).

Statistics: Kaplan-Meier with the log-rank test, Cox proportional hazards against vehicle; TGI on day 14.

Report the median survival per group in `medians.csv` and the TGI on day 14 in `tgi.csv`.
"""


def _lw(v, rng, aspect):
    w = (2 * v / aspect) ** (1 / 3)
    L = aspect * w
    return L * (1 + rng.normal(0, 0.04)), w * (1 + rng.normal(0, 0.04))


def make_study(folder, seed=0, plant=(), n_per_group=8, groups=("vehicle", "drug_A", "drug_B"), study_end=42,
               endpoint_mm3=1500.0, days=DAYS, sheet=True, rates=None):
    rng = np.random.default_rng(seed)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rates = dict(RATES, **(rates or {}))
    meas, surv, truth = [], [], {"groups": list(groups), "rates": {}, "removed": {}, "plant": list(plant),
                                 "endpoint_mm3": endpoint_mm3, "study_end": study_end}
    k = 0
    for gi, g in enumerate(groups):
        n = 3 if ("few_animals" in plant and gi == len(groups) - 1) else n_per_group
        r_g = rates.get(g, 0.08)
        truth["rates"][g] = r_g
        for _ in range(n):
            k += 1
            a = f"M{k:02d}"
            v0 = 120 * math.exp(rng.normal(0, 0.18))
            if "unequal_start" in plant and gi == len(groups) - 1:
                v0 *= 1.8
            r = max(0.005, r_g + rng.normal(0, 0.015))
            aspect = rng.uniform(1.25, 1.6)
            w0 = rng.normal(20.0, 1.2)
            tox = 0.004 if g == "drug_B" else 0.0
            heavy = "weight_loss" in plant and gi == len(groups) - 1 and _ == 0
            end = min(study_end, 21) if ("followup" in plant and gi == len(groups) - 1) else study_end
            removed, reason = None, "end of study" if end == study_end else "moved to another study"
            for d in days:
                if d > end:
                    break
                v = v0 * math.exp(r * d)
                L, W = _lw(v, rng, aspect)
                loss = (0.25 * min(d, 14) / 14) if heavy else tox * min(d, 14)
                bw = w0 * (1 + 0.003 * d - loss) + rng.normal(0, 0.25)
                meas.append({"animal": a, "group": g, "day": d, "length_mm": round(L, 2), "width_mm": round(W, 2),
                             "body_weight_g": round(bw, 2)})
                if L * W * W / 2 >= endpoint_mm3 and d > 0:
                    removed, reason = d, "humane endpoint: tumour volume"
                    break
            time = removed if removed is not None else end
            truth["removed"][a] = removed
            surv.append({"animal": a, "group": g, "time": time, "status": 1 if removed is not None else 0,
                         "reason": reason})
    M = pd.DataFrame(meas)
    S = pd.DataFrame(surv)
    if "after_death" in plant:
        dead = S[S["status"] == 1]
        if len(dead):
            a = dead.iloc[0]["animal"]
            t = int(dead.iloc[0]["time"])
            last = M[M["animal"] == a].iloc[-1].to_dict()
            for d in [x for x in days if x > t][:2]:
                M = pd.concat([M, pd.DataFrame([{**last, "day": d}])], ignore_index=True)
            truth["after_death"] = a
    if "duplicate_id" in plant:
        row = S.iloc[len(S) // 2].to_dict()
        S = pd.concat([S, pd.DataFrame([{**row, "time": row["time"] - 3 if row["time"] > 3 else row["time"] + 3}])],
                      ignore_index=True)
        truth["duplicate_id"] = row["animal"]
    if "backwards_censoring" in plant:
        S["status"] = 1 - S["status"]
    if "r_coding" in plant:
        S["status"] = S["status"] + 1
    if "status_words" in plant:
        S["status"] = S["status"].map({1: "dead", 0: "alive"})
    M.to_csv(folder / "measurements.csv", index=False)
    S.to_csv(folder / "survival.csv", index=False)
    truth["events"] = {g: int(sum(1 for s in surv if s["group"] == g and s["status"] == 1)) for g in groups}
    truth["animals"] = {g: int(sum(1 for s in surv if s["group"] == g)) for g in groups}
    if sheet:
        (folder / "experiment.md").write_text(SHEET.format(groups=", ".join(groups), endpoint=endpoint_mm3))
    return truth


SURV_SHEET = """# Survival after treatment

{n} mice per group ({groups}); time from treatment start to death or humane endpoint (days); status 1 = event,
0 = censored. Compare survival with the log-rank test and estimate the hazard ratio of treatment vs control.
"""


def make_survival_table(folder, seed=0, plant=(), n_per_group=20, groups=("control", "treated"), hr=0.5,
                        median_control=30.0, follow_up=90.0, sheet=True):
    """Exponential survival (control median given, treated hazard x hr), uniform censoring, administrative censoring at
    follow_up. plant 'nonph': the treated group's hazard is 3x the control's for the first 15 days, then 0.2x."""
    rng = np.random.default_rng(seed)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    lam0 = math.log(2) / median_control
    rows, k = [], 0
    for gi, g in enumerate(groups):
        for _ in range(n_per_group):
            k += 1
            if "nonph" in plant and gi == 1:
                t1 = rng.exponential(1 / (3 * lam0))
                t = t1 if t1 < 15 else 15 + rng.exponential(1 / (0.2 * lam0))
            else:
                t = rng.exponential(1 / (lam0 * (hr if gi == 1 else 1.0)))
            c = rng.uniform(0.3 * follow_up, 1.5 * follow_up)
            end = follow_up * (0.4 if ("followup" in plant and gi == len(groups) - 1) else 1.0)
            time = min(t, c, end)
            rows.append({"animal": f"A{k:03d}", "group": g, "time": round(time, 1), "status": int(t <= min(c, end))})
    S = pd.DataFrame(rows)
    if "backwards_censoring" in plant:
        S["status"] = 1 - S["status"]
    if "duplicate_id" in plant:
        S = pd.concat([S, S.iloc[[3]]], ignore_index=True)
    S.to_csv(folder / "survival.csv", index=False)
    if sheet:
        (folder / "experiment.md").write_text(SURV_SHEET.format(n=n_per_group, groups=", ".join(groups)))
    return {"groups": list(groups), "hr": hr, "plant": list(plant), "events": int(S["status"].sum())}
