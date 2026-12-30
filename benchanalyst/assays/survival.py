"""Survival and in vivo tumour growth: tables of animals (or subjects) in, Kaplan-Meier, log-rank, Cox and tumour growth
out, with the checks that catch what a script silently gets wrong.

Input. CSV/XLSX tables, read by column names (or a {role: column} map from the sheet):
  - measurements, one row per animal and time point: animal id, group, day (or date), tumour length and width (mm;
    or a volume column), body weight, optionally an event/status column and a reason for removal;
  - a survival table, one row per animal: time, event (or censoring), group, reason, other covariates.
Both can be given together: the survival table then gives time and event, the measurements tumour growth.

Event coding. 0/1 (1 = event), R's 1/2 (2 = event), words (dead, died, humane endpoint ... vs alive, censored, end of
study ...), a censoring column (1 = censored), or a reason column alone. The coding used is reported, and can be set
(event_values / censor_values), inverted (invert_event) or decided per reason (event_reasons / censor_reasons); the
scientist confirms it on the review card before the analysis.

Survival. Kaplan-Meier per group with Greenwood log-scale CIs, medians with CIs and numbers at risk as R's survfit
gives them; the log-rank test (stratified on request, pairwise with Holm's adjustment for more than two groups); Cox
proportional hazards (Efron ties) with HRs and Wald CIs; the proportional-hazards test of R's cox.zph on Schoenfeld
residuals (survival_stats.py).

Tumour growth. Volume = L x W^2 / 2 by default (VOLUME_FORMULAS; the longer diameter is the length); volume relative to
each animal's baseline; growth curves per group (mean +- SEM) in two views, never one silently: "available" (the
animals still measured that day; after humane-endpoint removals these are the smaller tumours) and "locf" (each
removed animal's last volume carried forward); tumour growth inhibition at a stated day (delta: 1 - dT/dC, or ratio:
1 - T/C) with a bootstrap CI; per-animal log-linear growth rates and doubling times; a mixed model on log volume (group
x day, random intercept, and slope when it fits) through stats.mixed_model; time to reach a volume threshold as a
survival endpoint; body-weight change; best response for a waterfall plot.

Checks (findings): censoring coded backwards; humane-endpoint dropouts that bias late group means; unequal starting
volumes; proportional hazards violated; too few animals or events per group; follow-up that differs between groups;
weight loss beyond the limit; duplicate animal ids; measurements after a recorded death; ARRIVE items missing from the
sheet (info).

The session records each step (recipe ops) so replay() reruns the analysis without the model; methods_text() writes the
methods paragraph from the recipe.
"""

import functools
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import DATA_QUALITY, Finding
from . import survival_stats as ss

SUFFIXES = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls"}
VOLUME_FORMULAS = {
    "lw2_half": ("L × W² / 2", lambda L, W: L * W * W / 2.0),
    "pi6_lw2": ("π/6 × L × W²", lambda L, W: math.pi / 6.0 * L * W * W),
    "pi6_lw_15": ("π/6 × (L × W)^1.5", lambda L, W: math.pi / 6.0 * (L * W) ** 1.5),
    "given": ("the volume column of the file", None),
}
DEFAULT_FORMULA = "lw2_half"
WEIGHT_LOSS_LIMIT = 20.0        # % below baseline body weight
MIN_ANIMALS = 5                 # per group, below this: a finding
MIN_EVENTS = 3                  # per group, below this the median and the log-rank test say little
COX_EPV = 10                    # events per Cox coefficient
BASELINE_RATIO = 1.3            # group geometric means of the starting volume further apart than this: a finding
FOLLOWUP_RATIO = 0.6            # a group's median follow-up below this fraction of the others': a finding
N_BOOT = 2000
SYNERGY_DAYS = 10               # default number of days the synergy model is refitted at (the last always included)
CONTROL = re.compile(r"^\s*(wt|wild[ _-]?type|control|ctrl|ctl|vehicle|veh|untreated|mock|sham|placebo|naive|saline|"
                     r"pbs|dmso|isotype|igg|.*\bcontrols?\b|.*\bvehicle\b|.*\bplacebo\b.*|"
                     # clinical comparator arms, as the whole name ("pembrolizumab + standard care" is not one)
                     r"(the\s+)?standard[ _-]+(of[ _-]+)?(care|therapy|treatment)|soc|chemo(therapy)?|"
                     r"best[ _-]+supportive[ _-]+care|bsc|usual[ _-]+care|observation|"
                     r"physician'?s?[ _-]+choice)(\s+(alone|only|arm))?\s*$", re.I)
COMBO_SPLIT = re.compile(r"\s*(?:\+|_|&|/|\bplus\b|\band\b|\bwith\b)\s*", re.I)
TIME_UNITS = (("months", r"months?|mos?|mths?"), ("weeks", r"weeks?|wks?"), ("years", r"years?|yrs?"),
              ("days", r"days?|d"))

# column names by role (normalized: lower case, non-alphanumerics -> _)
ROLE_NAMES = {
    "animal": ("animal", "animal_id", "animalid", "animal_no", "mouse", "mouse_id", "mouseid", "mouse_no", "id",
               "subject", "subject_id", "rat", "rat_id", "ear_tag", "eartag", "tag", "patient", "patient_id"),
    "group": ("group", "treatment", "arm", "cohort", "condition", "genotype", "regimen", "treatment_group",
              "dose_group", "group_name"),
    "censor": ("censor", "censored", "censoring", "is_censored", "cens"),
    "event": ("event", "status", "dead", "death", "died", "event_flag", "fustat", "vital_status", "os_event",
              "efs_event", "endpoint_reached", "event_status", "death_event"),
    "reason": ("reason", "removal_reason", "reason_for_removal", "cause", "cause_of_death", "fate", "removal",
               "termination_reason", "endpoint", "outcome", "comment", "comments", "notes", "note"),
    "date": ("date", "measurement_date", "meas_date", "visit_date", "day_date"),
    "death_day": ("death_day", "day_of_death", "endpoint_day", "removal_day", "day_removed", "euthanasia_day"),
    "death_date": ("death_date", "date_of_death", "removal_date", "euthanasia_date", "endpoint_date"),
    "start_date": ("implant_date", "inoculation_date", "start_date", "randomization_date", "randomisation_date",
                   "treatment_start", "enrolment_date", "enrollment_date", "day0_date"),
    "day": ("day", "days", "study_day", "dpi", "day_post_implant", "days_post_implant", "days_post_inoculation",
            "days_post_treatment", "time_day", "time_days", "timepoint", "time_point", "day_of_study"),
    "time": ("time", "survival_time", "time_to_event", "tte", "os", "os_days", "survival_days", "days_survived",
             "futime", "follow_up", "followup", "follow_up_days", "time_days", "days", "day", "survival",
             "efs", "pfs", "dfs", "rfs", "dss", "mfs", "ttp", "ttf", "months", "time_months", "weeks", "years",
             "os_months", "efs_months", "pfs_months", "dfs_months", "rfs_months", "survival_months",
             "follow_up_months", "followup_months", "time_weeks", "time_years", "os_time", "efs_time", "pfs_time"),
    "volume": ("volume", "volume_mm3", "tumor_volume", "tumour_volume", "tv", "vol", "tumor_volume_mm3",
               "tumour_volume_mm3", "tumor_vol", "tumour_vol"),
    "length": ("length", "length_mm", "l", "l_mm", "tumor_length", "tumour_length", "long_axis", "major",
               "major_axis", "longest", "diameter_long", "d1", "long", "tumor_length_mm", "tumour_length_mm"),
    "width": ("width", "width_mm", "w", "w_mm", "tumor_width", "tumour_width", "short_axis", "minor", "minor_axis",
              "shortest", "diameter_short", "d2", "short", "tumor_width_mm", "tumour_width_mm"),
    "weight": ("weight", "weight_g", "body_weight", "bodyweight", "bw", "bw_g", "body_weight_g", "mass", "body_mass"),
}
ROLE_ORDER = ("animal", "group", "censor", "event", "reason", "death_date", "start_date", "date", "death_day", "day",
              "time", "volume", "length", "width", "weight")
ROLE_FALLBACK = {
    "volume": r"(^|_)(tumou?r_)?vol(ume)?(_|$)",
    "length": r"(^|_)(length|long|major)(_|$)",
    "width": r"(^|_)(width|short|minor)(_|$)",
    "weight": r"(^|_)(body_?weight|bw|weight)(_|$)",
    "censor": r"censor",
    "reason": r"(reason|cause|fate|removal)",
    "date": r"(^|_)date(_|$)",
    # an endpoint's time in any unit: efs_months, pfs_days, os_time, time_to_progression_weeks, survival_years ...
    "time": r"^(efs|pfs|os|dfs|rfs|dss|mfs|ttp|ttf|survival|follow_?up|time(_to_[a-z]+)?)(_(time|months?|mos?|mths?|"
            r"weeks?|wks?|years?|yrs?|days?|d))?$",
    "event": r"^(efs|pfs|os|dfs|rfs|dss|mfs|ttp|survival)_?(event|status|flag|ind(icator)?)$",
}
EVENT_WORDS = ("dead", "died", "death", "deceased", "event", "yes", "true", "y", "endpoint", "humane endpoint",
               "euthanized", "euthanised", "found dead", "moribund", "progressed", "progression", "relapse", "failed")
CENSOR_WORDS = ("alive", "censored", "censor", "no", "false", "n", "survived", "survivor", "end of study",
                "study end", "lost", "lost to follow-up", "withdrawn", "")
REASON_EVENT = re.compile(r"(found dead|dead|died|death|moribund|humane|endpoint|tumou?r (burden|size|volume)|"
                          r"burden|volume limit|ulcer|weight loss|cachexi|euthan|morbid|progress|sacrificed for tumou?r)",
                          re.I)
REASON_CENSOR = re.compile(r"(end of (the )?study|study end|terminal|scheduled|planned|alive|survived|lost|accident|"
                           r"technical|unrelated|fight|escaped|withdrawn|sampling|censor|no event|non[- ]?tumou?r|"
                           r"anaesthe|anesthe)", re.I)
HUMANE = re.compile(r"(humane|tumou?r (burden|size|volume)|volume limit|ulcer|weight loss|moribund|cachexi|euthan)", re.I)

ARRIVE = (  # ARRIVE 2.0 Essential 10 items the sheet can state (10, results, is the analysis itself)
    ("study design (groups and controls)", r"(control|vehicle|placebo|sham)"),
    ("sample size (how it was decided)", r"(sample size|power (analysis|calculation)|animals per group|mice per group|"
                                         r"\bn\s*=\s*\d+)"),
    ("inclusion and exclusion criteria", r"(inclusion|exclusion|exclude[ds]? (if|when|animals))"),
    ("randomisation", r"randomi[sz]"),
    ("blinding", r"(blind|masked)"),
    ("outcome measures (primary endpoint)", r"(primary (outcome|endpoint)|outcome measure|endpoint)"),
    ("statistical methods", r"(log-?rank|kaplan|cox|statistic|t-?test|anova|mixed model)"),
    ("experimental animals (species, strain, sex, age)", None),
    ("experimental procedures (implantation, dosing, schedule)", r"(implant|inject|inocul|mg/kg|dose|dosing|"
                                                                 r"subcutaneous|s\.c\.|i\.p\.|oral|gavage|schedule)"),
    ("humane endpoints", r"humane endpoint|endpoint criteria|tumou?r (volume|size) limit"),
)
STRAINS = r"(balb/?c|c57bl|nsg|nod|scid|nude|athymic|fvb|129|sprague|wistar|cd-?1|swiss)"

# file-level problems the report must name (finish checks it); words a report uses for each
DATA_QUALITY.update({
    "survival.duplicate_id": ("duplicate", "twice", "two rows", "same id", "same animal", "repeated", "two groups"),
    "survival.censoring_backwards": ("backward", "invert", "swap", "reversed", "coding", "coded", "censor"),
    "survival.measurement_after_death": ("after death", "after its death", "after the death", "after it died",
                                         "after removal", "dead", "after the recorded"),
    "tumour.dropout_bias": ("humane", "endpoint", "removed", "dropout", "drop out", "dropped", "survivor", "carried",
                            "locf", "last observation"),
    "tumour.unequal_baseline": ("baseline", "starting", "start", "randomi", "unequal", "day 0"),
    "tumour.weight_loss": ("weight", "body weight", "weight loss"),
})


class SurvivalError(ValueError):
    pass


# ------------------------------------------------------------------ several datasets in one session
# A session holds one or more datasets (populations, cohorts, experiments), each with its own tables, endpoints,
# results and findings. A single dataset loaded without a name keeps the artifact IDs survival/... and tumour/...;
# a named dataset (or a second one) puts its name after the first segment: survival/<dataset>/..., tumour/<dataset>/...
DATASET_STATE = ("long", "animals", "endpoints", "info", "results")
# names that would collide with the IDs of an unnamed dataset (survival/survival/..., tumour/group/...) or with "all"
RESERVED_DATASETS = {"all", "survival", "group", "animals", "animal", "baseline", "growth", "tgi", "mixed", "synergy",
                     "waterfall", "measurements", "weight", "curve", "censored", "risk", "logrank", "cox", "dataset"}


def dataset_id(aid, prefix):
    """An artifact ID with the dataset's name after its first segment (survival/... and tumour/... only)."""
    if not prefix or not isinstance(aid, str):
        return aid
    head, sep, rest = aid.partition("/")
    return f"{head}/{prefix}/{rest}" if sep and head in ("survival", "tumour") else aid


class _DatasetStore:
    """The artifact store as one named dataset writes and reads it: IDs get the dataset's name (dataset_id)."""

    def __init__(self, base, prefix):
        self._base, self._prefix = base, prefix

    def number(self, id, *a, **k):
        return self._base.number(dataset_id(id, self._prefix), *a, **k)

    def table(self, id, *a, **k):
        return self._base.table(dataset_id(id, self._prefix), *a, **k)

    def text(self, id, *a, **k):
        return self._base.text(dataset_id(id, self._prefix), *a, **k)

    def figure(self, id, *a, **k):
        return self._base.figure(dataset_id(id, self._prefix), *a, **k)

    def get(self, id):
        return self._base.get(dataset_id(id, self._prefix))

    def __getattr__(self, name):
        return getattr(self._base, name)


def _new_dataset(prefix, files=()):
    return {"long": None, "animals": None, "endpoints": {}, "info": {}, "results": {}, "findings": [],
            "prefix": prefix, "files": list(files)}


def _prefix_ids(res, prefix):
    """Artifact IDs a step returns (artifact_prefix, value_id, ...) as the named dataset stores them."""
    if not prefix:
        return res
    if isinstance(res, dict):
        return {k: _prefix_ids(v, prefix) for k, v in res.items()}
    if isinstance(res, list):
        return [_prefix_ids(v, prefix) for v in res]
    if isinstance(res, str):
        if re.match(r"^(survival|tumour)/", res):
            return dataset_id(res, prefix)
        return re.sub(r"(?<=value_id=')(survival|tumour)/", lambda m: f"{m.group(1)}/{prefix}/", res)
    return res


def _norm(s):
    s = str(s).strip().lower().replace("³", "3").replace("²", "2").replace("µ", "u")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _r(x, nd=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, nd)


def _num(series):
    return pd.to_numeric(pd.Series(series).astype(str).str.replace(",", ".", regex=False).str.strip()
                         .replace({"": None, "nan": None, "NA": None, "na": None, "-": None}), errors="coerce")


def _op(fn):
    """Record a step (name and keyword arguments; '_'-prefixed ones are not recorded) unless the session is replaying."""
    @functools.wraps(fn)
    def wrap(self, **kw):
        ds = kw.pop("dataset", None)
        if fn.__name__ == "load":
            kw["dataset"] = ds
        else:   # the dataset(s) the step runs on: the only one, the one named, or each one ("all" or a list)
            names = self._targets(ds)
            if len(names) > 1 or ds == "all" or isinstance(ds, (list, tuple)):
                return {"datasets": {n: wrap(self, **kw, dataset=n) for n in names}}
            self.current = names[0]
        self._resolved = {}
        res = fn(self, **kw)
        if not self._replaying:
            rec = {"op": fn.__name__, **{k: v for k, v in kw.items() if not k.startswith("_") and k != "dataset"}}
            if self._tagged():
                rec["dataset"] = self.current
            if self._resolved:
                rec["_resolved"] = self._resolved
            self.ops.append(rec)
        return _prefix_ids(res, self._st()["prefix"])
    return wrap


def find_tables(data_dir):
    from ..datafiles import data_files
    return [p for p in data_files(data_dir, SUFFIXES) if p.suffix.lower() != ".txt" or _looks_tabular(p)]


def _looks_tabular(p):
    try:
        head = p.read_text(errors="replace")[:2000]
    except OSError:
        return False
    return head.count(",") + head.count("\t") > 10


def read_table(path):
    from ..tabular import dataframe
    df = dataframe(path)
    df.columns = [str(c).strip() for c in df.columns]
    return df


# ------------------------------------------------------------------ what kind of table (detection, agent note)
def table_hint(header):
    """'tumour' (measurements per animal and day), 'survival' (time + event per subject) or None, from a header row."""
    h = [_norm(c) for c in header if str(c).strip()]
    if not h or "well" in h:
        return None
    has = {r: any(x in ROLE_NAMES[r] for x in h) or bool(ROLE_FALLBACK.get(r) and any(re.search(ROLE_FALLBACK[r], x)
                                                                                     for x in h))
           for r in ROLE_NAMES}
    if (has["length"] and has["width"]) or has["volume"]:
        if has["animal"] or has["day"] or has["date"]:
            return "tumour"
    if (has["event"] or has["censor"]) and (has["time"] or has["day"] or has["death_day"]):
        return "survival"
    if has["animal"] and (has["day"] or has["date"]) and has["weight"]:
        return "tumour"
    return None


def folder_has_survival(data_dir):
    for p in find_tables(data_dir)[:40]:
        try:
            from ..tabular import rows
            rs = [r for r in rows(p, limit=6) if any(r)]
        except Exception:  # noqa: BLE001 - an unreadable file is not a survival table
            continue
        if rs and table_hint(rs[0]):
            return True
    return False


# ------------------------------------------------------------------ columns and event coding
def map_columns(df, columns=None):
    """{role: column} from the given map, then exact names, then name patterns. Each column has one role."""
    out, used = {}, set()
    norm = {c: _norm(c) for c in df.columns}
    for role, col in (columns or {}).items():
        if role not in ROLE_NAMES:
            raise SurvivalError(f"unknown column role {role!r}; roles are {sorted(ROLE_NAMES)}")
        hit = next((c for c in df.columns if c == col or norm[c] == _norm(col)), None)
        if hit is None:
            raise SurvivalError(f"no column {col!r} (for {role}) in the table; columns are {list(df.columns)}")
        out[role] = hit
        used.add(hit)
    for role in ROLE_ORDER:
        if role in out:
            continue
        hit = next((c for c in df.columns if c not in used and norm[c] in ROLE_NAMES[role]), None)
        if hit is None and role in ROLE_FALLBACK:
            hit = next((c for c in df.columns if c not in used and re.search(ROLE_FALLBACK[role], norm[c])
                        and not (role == "weight" and "tum" in norm[c])), None)
        if hit is not None:
            out[role] = hit
            used.add(hit)
    return out


def code_events(values, role="event", event_values=None, censor_values=None):
    """Event indicator (1 event, 0 censored) for a column's values. Returns (array, coding dict)."""
    raw = [("" if (v is None or (isinstance(v, float) and math.isnan(v))) else str(v).strip()) for v in values]
    low = [r.lower() for r in raw]
    uniq = sorted(set(low))

    def norm_num(x):
        try:
            f = float(x)
            return str(int(f)) if f.is_integer() else str(f)
        except ValueError:
            return x
    low_n = [norm_num(x) for x in low]
    uniq_n = sorted(set(low_n))
    if event_values is not None or censor_values is not None:
        ev = {norm_num(str(v).strip().lower()) for v in (event_values or [])}
        ce = {norm_num(str(v).strip().lower()) for v in (censor_values or [])}
        if event_values is None:
            ev = {u for u in uniq_n if u not in ce}
        if censor_values is None:
            ce = {u for u in uniq_n if u not in ev}
        unknown = [u for u in uniq_n if u not in ev and u not in ce]
        if unknown:
            raise SurvivalError(f"values {unknown} of the {role} column are neither event_values nor censor_values")
        out = np.array([1 if x in ev else 0 for x in low_n])
        rule = "as given"
    elif role == "censor":
        if set(uniq_n) <= {"0", "1", ""}:
            out = np.array([0 if x == "1" else 1 for x in low_n])
            ev, ce, rule = {"0"}, {"1"}, "censoring column, 1 = censored"
        else:
            cen = {u for u in uniq_n if u in ("yes", "true", "y", "censored", "censor")}
            if not cen:
                raise SurvivalError(f"cannot read the censoring column's values {uniq_n}; give censor_values")
            out = np.array([0 if x in cen else 1 for x in low_n])
            ev, ce, rule = set(uniq_n) - cen, cen, "censoring column"
    else:
        nums = set(uniq_n) - {""}
        if nums <= {"0", "1"}:
            ev, ce, rule = {"1"}, {"0", ""}, "0/1, 1 = event"
        elif nums <= {"1", "2"} and nums:
            ev, ce, rule = {"2"}, {"1", ""}, "1/2, 2 = event (R's convention)"
        else:
            ev = {u for u in uniq_n if u in EVENT_WORDS or REASON_EVENT.search(u)}
            ce = {u for u in uniq_n if u in CENSOR_WORDS or (REASON_CENSOR.search(u) and u not in ev)}
            unknown = [u for u in uniq_n if u not in ev and u not in ce]
            if unknown:
                raise SurvivalError(f"cannot tell which values of the {role} column are events: {unknown}; give "
                                    "event_values (and censor_values)")
            rule = "words (dead/died/endpoint = event; alive/censored/end of study = censored)"
        out = np.array([1 if x in ev else 0 for x in low_n])
    counts = {u: int(sum(1 for x in low_n if x == u)) for u in uniq_n}
    return out, {"role": role, "rule": rule, "event_values": sorted(ev & set(uniq_n)),
                 "censor_values": sorted(ce & set(uniq_n)), "counts": counts}


def classify_reason(reason, event_reasons=None, censor_reasons=None):
    """'event', 'censored' or None for a reason text; the scientist's lists first (substring match)."""
    r = str(reason or "").strip()
    if not r or r.lower() in ("nan", "none"):
        return None
    low = r.lower()
    for x in event_reasons or []:
        if str(x).lower() and (str(x).lower() == low or str(x).lower() in low):
            return "event"
    for x in censor_reasons or []:
        if str(x).lower() and (str(x).lower() == low or str(x).lower() in low):
            return "censored"
    if REASON_CENSOR.search(low) and not re.search(r"found dead|died|moribund|humane", low):
        return "censored"
    if REASON_EVENT.search(low):
        return "event"
    return None


def control_of(groups):
    return next((g for g in groups if CONTROL.match(str(g))), None)


def time_unit_of(name):
    """'months', 'weeks', 'years' or 'days' from a column name such as efs_months, OS (mo), time_wk; None if it
    names no unit."""
    n = _norm(name)
    for unit, pat in TIME_UNITS:
        if re.search(rf"(^|_)({pat})(_|$)", n) and not (unit == "days" and n in ("d",)):
            return unit
    return None


def time_unit_from_text(text):
    """The time unit a sheet states for survival times ('time in months', 'follow-up (weeks)', 'months from
    randomisation'), or None."""
    t = str(text or "").lower()
    for unit, word in (("months", "month"), ("weeks", "week"), ("years", "year"), ("days", "day")):
        if re.search(rf"\b(survival|time|follow[- ]?up|efs|pfs|os|dfs|rfs|event[- ]free|progression[- ]free)\b"
                     rf"[^.\n]{{0,40}}\b{word}s?\b|\b{word}s\b[^.\n]{{0,20}}\b(from|since|after)\b"
                     rf"[^.\n]{{0,30}}\b(randomi[sz]ation|enrol+ment|diagnosis|surgery|treatment|inoculation|"
                     rf"implant)", t):
            return unit
    return None


def _override(ev, reasons, event_reasons=None, censor_reasons=None):
    """The scientist's endpoint definition: reasons they listed as events (or as censoring) set the event indicator,
    whatever the status column says. Only their lists count here, not the default reading of reason words. Returns
    (indicator, how many were changed)."""
    if not event_reasons and not censor_reasons:
        return ev, 0
    ev = np.asarray(ev).copy()
    n = 0
    lists = [(str(x).strip().lower(), 1) for x in event_reasons or [] if str(x).strip()] + \
        [(str(x).strip().lower(), 0) for x in censor_reasons or [] if str(x).strip()]
    for i, r in enumerate(reasons):
        low = str(r or "").strip().lower()
        if not low or low == "nan":
            continue
        hit = next((v for x, v in lists if x == low), None)
        if hit is None:
            hit = next((v for x, v in lists if x in low), None)
        if hit is not None and ev[i] != hit:
            ev[i] = hit
            n += 1
    return ev, n


# ------------------------------------------------------------------ the session
class SurvivalSession:
    # Each dataset (self.datasets[name]) holds, for the dataset the current step runs on (self.current):
    #   long       measurements: animal, group, day, length, width, volume, weight
    #   animals    one row per animal: animal, group, time, event, reason, ...
    #   endpoints  endpoint -> (animal, group, time, event) (+ covariates)
    #   info       files, mapping, coding, formula, units, study end
    #   results, findings (the dataset's own), prefix (its name in artifact IDs; None: today's unnamed IDs), files
    # self.long, self.animals, ... and self.store are the current dataset's.
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.ops: list[dict] = []
        self.datasets: dict[str, dict] = {}
        self.current: str | None = None
        self._blank = _new_dataset(None)
        self.figures = True
        self._replaying = False
        self._resolved = {}

    # ------------------------------------------------------------ datasets
    def _st(self):
        return self.datasets.get(self.current) or self._blank

    @property
    def store(self):
        p = self._st()["prefix"]
        return _DatasetStore(self._store, p) if p else self._store

    @store.setter
    def store(self, value):
        self._store = value

    @property
    def findings(self):
        """The current dataset's findings (all_findings() has every dataset's)."""
        return self._st()["findings"]

    @findings.setter
    def findings(self, value):
        self._st()["findings"] = list(value)

    def all_findings(self):
        """Every dataset's findings; a named dataset's carry its name (message, a 'dataset:<name>' sample, evidence) so
        the same check on two datasets stays two findings."""
        out = []
        for name, st in self.datasets.items():
            for f in st["findings"]:
                if len(self.datasets) > 1 and isinstance(f.evidence.get("rerun_args"), dict):
                    # the suggested re-run (e.g. survival_load invert_event) is of this dataset
                    f = Finding(f.code, f.severity, f.message, list(f.samples),
                                {**f.evidence, "rerun_args": {**f.evidence["rerun_args"], "dataset": name}})
                if st["prefix"]:
                    f = Finding(f.code, f.severity, f"{name}: {f.message}", [*f.samples, f"dataset:{name}"],
                                {**f.evidence, "dataset": name})
                out.append(f)
        return out

    def _tagged(self):
        """Steps name their dataset in the recipe (and IDs carry it) once a dataset is named or there are several."""
        return bool(self._st()["prefix"]) or len(self.datasets) > 1

    def _targets(self, dataset=None):
        """The datasets a step runs on: the only one, the one named (name, file name or file stem), each of a list, or
        every one for 'all'. Several datasets and none named: refused with the list."""
        if not self.datasets:
            raise SurvivalError("no survival data loaded: call survival_load first")
        names = list(self.datasets)
        if dataset in (None, ""):
            if len(names) == 1:
                return names
            raise SurvivalError(f"{len(names)} datasets are loaded ({', '.join(names)}): name one with dataset=..., "
                                "or dataset='all' to run the step on each")
        if dataset == "all":
            return names
        out = []
        for d in (dataset if isinstance(dataset, (list, tuple)) else [dataset]):
            d = str(d).strip()
            hit = next((n for n in names if n == d or n == clean_id_part(d)), None) or next(
                (n for n in names if any(d in (f, Path(f).name, Path(f).stem) for f in self.datasets[n]["files"])),
                None)
            if hit is None:
                raise SurvivalError(f"no dataset {d!r}; datasets are {names}")
            out.append(hit)
        return list(dict.fromkeys(out))

    def use(self, dataset=None):
        """Make one dataset the current one (for review_payload, apply_review, table); returns its name."""
        names = self._targets(dataset)
        if len(names) > 1:
            raise SurvivalError(f"name one dataset ({', '.join(names)})")
        self.current = names[0]
        return self.current

    def dataset_names(self):
        return list(self.datasets)

    def id_of(self, aid):
        """An artifact ID as the current dataset stores it."""
        return dataset_id(aid, self._st()["prefix"])

    def _owners(self, ops=None):
        """The dataset each recorded step belongs to (None: a recipe from before datasets were named)."""
        out, last = [], None
        for o in self.ops if ops is None else ops:
            if o["op"] == "load":
                last = o.get("dataset") or (o.get("_resolved") or {}).get("dataset")
                out.append(last)
            else:
                out.append(o.get("dataset") or last)
        return out

    def _load_target(self, dataset, files, legacy=None):
        """(name, prefix) of the dataset a load fills: the one named (a new name is a new dataset), else the dataset
        loaded from the same files, else the only unnamed dataset (first load: today's IDs) or a new one named after
        the first file."""
        if dataset not in (None, ""):
            key = clean_id_part(str(dataset).strip())
            if key in self.datasets:
                return key, self.datasets[key]["prefix"]
            if key.lower() in RESERVED_DATASETS or key.lower().startswith("threshold_"):
                raise SurvivalError(f"the dataset name {dataset!r} is reserved (" + (
                    "dataset='all' runs a step on every dataset" if key.lower() == "all" else
                    "it would collide with the artifact IDs of an unnamed dataset") + f"); use e.g. {key}_data")
            return key, (None if legacy else key)
        same = next((k for k, st in self.datasets.items() if st["files"] == list(files)), None)
        if same is not None:
            return same, self.datasets[same]["prefix"]
        stem = clean_id_part(Path(files[0]).stem) if files else "data"
        if stem.lower() in RESERVED_DATASETS or stem.lower().startswith("threshold_"):
            stem += "_data"
        key, k = stem, 2
        while key in self.datasets:
            key, k = f"{stem}_{k}", k + 1
        if not self.datasets:
            return key, (key if legacy is False else None)
        return key, (None if legacy else key)

    # ------------------------------------------------------------ helpers
    def _add(self, f: Finding):
        key = (f.code, tuple(sorted(map(str, f.samples))))
        self.findings = [g for g in self.findings if (g.code, tuple(sorted(map(str, g.samples)))) != key]
        self.findings.append(f)
        return f

    def _drop(self, code):
        self.findings = [g for g in self.findings if g.code != code]

    def sample_names(self):
        return list(dict.fromkeys(a for st in self.datasets.values() if st["animals"] is not None
                                  for a in st["animals"]["animal"]))

    def groups(self, df=None):
        df = self.animals if df is None else df
        if df is None:
            return []
        gs = list(dict.fromkeys(df["group"]))
        ctrl = control_of(gs)
        return ([ctrl] if ctrl else []) + sorted([g for g in gs if g != ctrl], key=ss._natural)

    def _num(self, aid, value, unit="", label="", prov=None):
        self.store.number(aid, value if value is not None and np.isfinite(value) else float("nan"), unit, label,
                          prov or {})

    def _need(self, what="animals"):
        if what == "animals" and (self.animals is None or self.animals.empty):
            raise SurvivalError("no survival data loaded: call survival_load first")
        if what == "long" and (self.long is None or self.long.empty or "volume" not in self.long
                               or self.long["volume"].notna().sum() == 0):
            raise SurvivalError("no tumour measurements (length and width, or volume, per animal and day) were loaded")

    # ------------------------------------------------------------ load
    @_op
    def load(self, files=None, dataset=None, _legacy=None, _paths=None, **kw):
        """Load tables as one dataset (see _fill): dataset names it (a new name adds a dataset, a known one replaces
        it); without a name the dataset loaded from the same files is replaced, the first load is the one unnamed
        dataset (today's artifact IDs), and other files become a new dataset named after the first file. Loading a
        dataset never discards the others."""
        paths = [Path(p) for p in (_paths or [])]
        names = list(files) if files else [p.name for p in paths]
        key, prefix = self._load_target(dataset, names, _legacy)
        prev_current, prev = self.current, self.datasets.get(key)
        self.datasets[key] = _new_dataset(prefix, names)
        self.current = key
        try:
            res = self._fill(files=files, _paths=_paths, **kw)
        except Exception:
            if prev is None:
                self.datasets.pop(key, None)
            else:
                self.datasets[key] = prev
            self.current = prev_current if prev_current in self.datasets else key if prev is not None else None
            raise
        if prev is not None and not self._replaying:      # the replaced dataset's earlier steps leave the recipe
            self.ops = [o for o, w in zip(self.ops, self._owners()) if w != key]
        self._resolved.update(dataset=key, legacy=prefix is None)
        return res

    def _fill(self, files=None, columns=None, event_values=None, censor_values=None, invert_event=False,
              event_reasons=None, censor_reasons=None, volume_formula=DEFAULT_FORMULA, day_zero=None,
              weight_loss_limit_pct=WEIGHT_LOSS_LIMIT, time_unit=None, subjects=None, _paths=None, _sheet=""):
        """Read the tables (paths in _paths; names in files), map the columns, code the events, compute volumes and
        the per-animal survival table, and run the data checks. time_unit (days, weeks, months, years) is the unit
        of survival times, by default from the time column's name, then the sheet, then days; subjects ('animals' or
        'patients') is the noun for counts, by default patients when the id column, the unit or the sheet says so."""
        if volume_formula not in VOLUME_FORMULAS:
            raise SurvivalError(f"volume_formula is one of {sorted(VOLUME_FORMULAS)}")
        if time_unit not in (None, "", "auto", "days", "weeks", "months", "years"):
            raise SurvivalError("time_unit is one of days, weeks, months, years (or auto)")
        if subjects not in (None, "", "auto", "animals", "patients", "subjects"):
            raise SurvivalError("subjects is one of animals, patients, subjects (or auto)")
        paths = [Path(p) for p in (_paths or [])]
        if not paths:
            raise SurvivalError("no table files to load")
        self.findings = []
        self.endpoints, self.results = {}, {}
        self.info = {"files": [p.name for p in paths], "formula": volume_formula, "invert_event": bool(invert_event),
                     "weight_limit": float(weight_loss_limit_pct or WEIGHT_LOSS_LIMIT), "tables": {}}
        long_parts, table_parts = [], []
        per_file_cols = columns if isinstance(columns, dict) and all(isinstance(v, dict) for v in columns.values()) \
            else None
        for p in paths:
            df = read_table(p)
            cols = (per_file_cols or {}).get(p.name) if per_file_cols else columns
            m = map_columns(df, cols)
            kind = self._kind(df, m)
            self.info["tables"][p.name] = {"kind": kind, "columns": m, "rows": int(len(df))}
            (long_parts if kind == "measurements" else table_parts).append((p.name, df, m))
        if not long_parts and not table_parts:
            raise SurvivalError("no table with animals, time points or survival times was found")
        long = self._read_long(long_parts, day_zero) if long_parts else None
        table = self._read_table(table_parts, event_values, censor_values, invert_event, event_reasons,
                                 censor_reasons) if table_parts else None
        if long is not None:
            self._volumes(long, volume_formula)
        self.long = long
        self.animals = self._animal_table(long, table, event_values, censor_values, invert_event, event_reasons,
                                          censor_reasons)
        self.endpoints["survival"] = self.animals[["animal", "group", "time", "event"]].dropna(subset=["time"]) \
            .reset_index(drop=True) if self.animals["time"].notna().any() else None
        if self.endpoints["survival"] is None or self.endpoints["survival"].empty:
            self.endpoints.pop("survival")
        self._units(time_unit, subjects, _sheet)
        self._checks(weight_loss_limit_pct, _sheet)
        self._resolved = {"tables": self.info["tables"], "coding": self.info.get("coding"),
                          "study_end": self.info.get("study_end"), "time_unit": self.info["time_unit"],
                          "subjects": self.info["subjects"]}
        self._store_load()
        return self.describe()

    def _units(self, time_unit, subjects, sheet):
        """The unit of survival times and the noun for counts, with where each came from (info time_unit, subjects,
        units_from)."""
        tabs = self.info["tables"].values()
        surv_cols = [t["columns"].get("time") or t["columns"].get("day") or t["columns"].get("death_day")
                     for t in tabs if t["kind"] == "survival"]
        id_cols = [t["columns"].get("animal") for t in tabs if t["columns"].get("animal")]
        src = {}
        unit = time_unit if time_unit not in (None, "", "auto") else None
        if unit:
            src["time_unit"] = "given"
        else:
            from_col = next((u for u in (time_unit_of(c) for c in surv_cols if c) if u), None)
            if from_col:
                unit, src["time_unit"] = from_col, "column name"
            elif surv_cols and time_unit_from_text(sheet):
                unit, src["time_unit"] = time_unit_from_text(sheet), "sheet"
            else:   # measurement tables count days (dates are converted to days)
                unit, src["time_unit"] = "days", "default"
        noun = subjects if subjects not in (None, "", "auto") else None
        if noun:
            src["subjects"] = "given"
        else:
            sh = str(sheet or "").lower()
            if any(re.search(r"(^|_)(patient|pt|participant|case)s?(_|$)", _norm(c)) for c in id_cols):
                noun, src["subjects"] = "patients", "id column"
            elif self.long is None and unit in ("months", "years"):
                noun, src["subjects"] = "patients", f"times in {unit}"
            elif re.search(r"\b(patients?|participants?|clinical trial|randomi[sz]ed trial|phase (i{1,3}|[123]))\b",
                           sh) and not re.search(r"\b(mice|mouse|rats?|animals?|xenograft)\b", sh):
                noun, src["subjects"] = "patients", "sheet"
            else:
                noun, src["subjects"] = "animals", "default"
        self.info.update(time_unit=unit, subjects=noun, units_from=src)

    def _tu(self):
        return self.info.get("time_unit") or "days"

    def _subj(self):
        return self.info.get("subjects") or "animals"

    @staticmethod
    def _kind(df, m):
        """'measurements' (several rows per animal: days with volumes or weights) or 'survival' (one row per animal;
        a duplicated id there is a finding, not a time series)."""
        if "animal" not in m:
            return "survival"
        dup = float(df[m["animal"]].astype(str).str.strip().duplicated().mean()) if len(df) else 0.0
        growth = any(r in m for r in ("length", "width", "volume", "weight"))
        if ("day" in m or "date" in m) and (growth or dup > 0.5):
            return "measurements"
        if dup > 0.5 and "time" in m and not ("event" in m or "censor" in m):
            return "measurements"
        return "survival"

    def _days(self, df, m, day_zero):
        if "day" in m:
            return _num(df[m["day"]])
        col = m.get("date") or m.get("time")
        if col is None:
            raise SurvivalError("the measurement table needs a day or date column")
        if "date" not in m:
            return _num(df[col])
        d = pd.to_datetime(df[col], errors="coerce", dayfirst=False)
        if "start_date" in m:
            start = pd.to_datetime(df[m["start_date"]], errors="coerce")
            self.info["day_zero"] = f"each animal's {m['start_date']}"
        elif day_zero:
            start = pd.Series(pd.to_datetime(day_zero), index=df.index)
            self.info["day_zero"] = str(day_zero)
        else:
            start = pd.Series(d.min(), index=df.index)
            self.info["day_zero"] = f"the first measurement date ({d.min().date()})"
        return (d - start).dt.total_seconds() / 86400.0

    def _read_long(self, parts, day_zero):
        frames = []
        for name, df, m in parts:
            if "animal" not in m:
                raise SurvivalError(f"{name}: no animal id column (name it with columns={{'animal': ...}})")
            out = pd.DataFrame({"animal": df[m["animal"]].astype(str).str.strip(),
                                "group": df[m["group"]].astype(str).str.strip() if "group" in m else "all",
                                "day": self._days(df, m, day_zero)})
            for role in ("length", "width", "volume", "weight"):
                out[role] = _num(df[m[role]]) if role in m else np.nan
            out["event_raw"] = df[m["event"]] if "event" in m else (df[m["censor"]] if "censor" in m else None)
            out["event_role"] = "event" if "event" in m else ("censor" if "censor" in m else None)
            out["reason"] = df[m["reason"]].astype(str).str.strip() if "reason" in m else ""
            if "death_day" in m:
                out["death_day"] = _num(df[m["death_day"]])
            out["file"] = name
            frames.append(out)
        long = pd.concat(frames, ignore_index=True)
        bad = long["day"].isna().sum()
        if bad:
            self.info["rows_without_day"] = int(bad)
        long = long[long["day"].notna() & (long["animal"] != "")].copy()
        long = long.sort_values(["animal", "day"], kind="mergesort").reset_index(drop=True)
        # two rows for one animal on one day: recorded for the duplicate check, then averaged (an animal counts once)
        dup = long[long.duplicated(["animal", "day"], keep=False)]
        if len(dup):
            num = ["length", "width", "volume", "weight"]
            differ = dup.groupby(["animal", "day"])[num].nunique(dropna=True).gt(1).any(axis=1)
            self.info["same_day"] = {"animals": sorted(set(dup["animal"])),
                                     "differ": sorted({a for (a, _), v in differ.items() if v})}
            agg = {c: "mean" for c in num}
            agg.update({c: "last" for c in long.columns if c not in num + ["animal", "day"]})
            long = long.groupby(["animal", "day"], as_index=False, sort=False).agg(agg)
            long = long.sort_values(["animal", "day"], kind="mergesort").reset_index(drop=True)
        return long

    def _read_table(self, parts, event_values, censor_values, invert, event_reasons, censor_reasons):
        frames = []
        for name, df, m in parts:
            tcol = m.get("time") or m.get("day") or m.get("death_day")
            if tcol is None:
                raise SurvivalError(f"{name}: no time column for the survival table (columns={{'time': ...}})")
            out = pd.DataFrame({"animal": (df[m["animal"]].astype(str).str.strip() if "animal" in m
                                           else [f"row{i + 1}" for i in range(len(df))]),
                                "group": df[m["group"]].astype(str).str.strip() if "group" in m else "all",
                                "time": _num(df[tcol])})
            out["reason"] = df[m["reason"]].astype(str).str.strip() if "reason" in m else ""
            if "event" in m or "censor" in m:
                role = "event" if "event" in m else "censor"
                ev, coding = code_events(df[m[role]], role, event_values, censor_values)
                coding["column"] = m[role]
            elif "reason" in m:
                cls = [classify_reason(r, event_reasons, censor_reasons) for r in out["reason"]]
                unknown = sorted({r for r, c in zip(out["reason"], cls) if c is None and r and r.lower() != "nan"})
                if unknown:
                    raise SurvivalError(f"{name}: cannot tell whether these reasons are events: {unknown}; give "
                                        "event_reasons / censor_reasons")
                ev = np.array([1 if c == "event" else 0 for c in cls])
                coding = {"role": "reason", "column": m["reason"], "rule": "from the reason for removal",
                          "event_values": sorted({r for r, c in zip(out["reason"], cls) if c == "event"}),
                          "censor_values": sorted({r for r, c in zip(out["reason"], cls) if c != "event"})}
            else:
                raise SurvivalError(f"{name}: no event, status or censoring column (name it with "
                                    "columns={'event': ...})")
            if invert:
                ev = 1 - ev
            coding["inverted"] = bool(invert)
            ev, n_over = _override(ev, out["reason"], event_reasons, censor_reasons)
            if n_over:
                coding["overridden_by_reason"] = n_over
            out["event"] = ev
            out["source"] = name
            # other columns are covariates (sex, age, a stratum) for Cox and grouping
            for c in df.columns:
                if c not in m.values() and _norm(c) not in out.columns:
                    vals = _num(df[c])
                    out[c] = vals if vals.notna().mean() > 0.8 else df[c].astype(str).str.strip()
            self.info["coding"] = coding
            frames.append(out)
        return pd.concat(frames, ignore_index=True)

    def _volumes(self, long, formula):
        has_lw = long["length"].notna().any() and long["width"].notna().any()
        given = long["volume"].copy()
        if has_lw:
            L, W = long["length"].to_numpy(float), long["width"].to_numpy(float)
            swap = np.isfinite(L) & np.isfinite(W) & (W > L)
            if swap.any():
                self._add(Finding("tumour.width_gt_length", "info",
                                  f"{int(swap.sum())} measurement(s) have width > length; the longer diameter was used "
                                  "as the length.", sorted(set(long.loc[swap, "animal"]))[:20],
                                  {"rows": int(swap.sum())}))
            Lm, Wm = np.maximum(L, W), np.minimum(L, W)
            long["length"], long["width"] = Lm, Wm
            if formula != "given":
                long["volume"] = VOLUME_FORMULAS[formula][1](Lm, Wm)
                if given.notna().sum() >= 5:
                    ok = given.notna() & long["volume"].notna() & (long["volume"] > 0)
                    rel = (given[ok] / long.loc[ok, "volume"]).median() if ok.any() else float("nan")
                    if np.isfinite(rel) and abs(rel - 1) > 0.1:
                        self._add(Finding("tumour.formula_mismatch", "info",
                                          f"The file's volume column is {rel:.2f}x the volume from "
                                          f"{VOLUME_FORMULAS[formula][0]} (it may use another formula, e.g. π/6 × L × "
                                          "W² is 1.05x); the volumes reported here use the formula setting.", [],
                                          {"median_ratio": _r(rel)}))
        elif formula != "given" and given.notna().any():
            self.info["formula"] = "given"
        if long["volume"].notna().any():
            zeros = int((long["volume"] == 0).sum())
            if zeros:
                self._add(Finding("tumour.zero_volumes", "info",
                                  f"{zeros} measurement(s) are 0 (no palpable tumour); for log volumes and growth rates "
                                  "they are set to half the smallest measured volume.", [], {"rows": zeros}))

    def _animal_table(self, long, table, event_values, censor_values, invert, event_reasons, censor_reasons):
        rows = []
        if long is not None:
            coding = None
            if long["event_role"].notna().any():
                role = long["event_role"].dropna().iloc[0]
                raw = long["event_raw"].where(long["event_raw"].notna(), "")
                ev, coding = code_events(raw, role, event_values, censor_values)
                if invert:
                    ev = 1 - ev
                coding["inverted"] = bool(invert)
                long["event_row"] = ev
            for a, sub in long.groupby("animal", sort=False):
                sub = sub.sort_values("day")
                groups = list(dict.fromkeys(sub["group"]))
                reason = next((r for r in reversed(list(sub["reason"])) if r and r.lower() not in ("nan", "none")), "")
                last = float(sub["day"].max())
                ev_day = float("nan")
                if "event_row" in sub and coding is not None:
                    hit = sub.loc[sub["event_row"] == 1, "day"]
                    if len(hit):
                        ev_day = float(hit.min())
                if "death_day" in sub and sub["death_day"].notna().any():
                    ev_day = float(sub["death_day"].dropna().iloc[0])
                cls = classify_reason(reason, event_reasons, censor_reasons)
                if np.isfinite(ev_day):
                    time, event = ev_day, 1
                elif coding is not None:
                    time, event = last, 0
                elif cls is not None:
                    time, event = last, int(cls == "event")
                else:
                    time, event = float("nan"), np.nan
                if coding is not None and np.isfinite(time):     # the scientist's reasons decide over the column
                    event = int(_override(np.array([event]), [reason], event_reasons, censor_reasons)[0][0])
                vols = sub["volume"].dropna()
                wts = sub["weight"].dropna()
                rows.append({"animal": a, "group": groups[0], "groups_seen": groups, "time": time, "event": event,
                             "reason": reason, "first_day": float(sub["day"].min()), "last_day": last,
                             "baseline_volume": float(vols.iloc[0]) if len(vols) else float("nan"),
                             "baseline_weight": float(wts.iloc[0]) if len(wts) else float("nan"),
                             "source": "measurements"})
            if coding is not None:
                coding["column"] = next((t["columns"].get("event") or t["columns"].get("censor")
                                         for t in self.info["tables"].values() if t["kind"] == "measurements"
                                         and (t["columns"].get("event") or t["columns"].get("censor"))), None)
                self.info.setdefault("coding", coding)
            elif any(r["reason"] for r in rows):
                self.info.setdefault("coding", {"role": "reason", "column": next(
                    (t["columns"].get("reason") for t in self.info["tables"].values() if t["columns"].get("reason")),
                    None), "rule": "from the reason for removal (last measurement day)",
                    "event_values": sorted({r["reason"] for r in rows if classify_reason(
                        r["reason"], event_reasons, censor_reasons) == "event"}),
                    "censor_values": sorted({r["reason"] for r in rows if r["reason"] and classify_reason(
                        r["reason"], event_reasons, censor_reasons) != "event"}), "inverted": bool(invert)})
        an = pd.DataFrame(rows)
        if table is not None:
            # the survival table gives time and event; the measurements keep their growth columns
            tab = table.copy()
            if an.empty:
                an = tab
                an["groups_seen"] = [[g] for g in an["group"]]
            else:
                keep = an.set_index("animal")
                merged = []
                for _, r in tab.iterrows():
                    base = keep.loc[r["animal"]].to_dict() if r["animal"] in keep.index and \
                        not isinstance(keep.loc[r["animal"]], pd.DataFrame) else {}
                    merged.append({**base, **r.to_dict()})
                only_meas = [a for a in keep.index if a not in set(tab["animal"])]
                if only_meas:
                    self._add(Finding("survival.animals_not_in_table", "info",
                                      f"{len(only_meas)} animal(s) have measurements but no row in the survival table "
                                      f"({', '.join(only_meas[:10])}); they are left out of the survival analysis.",
                                      only_meas[:20], {}))
                an = pd.DataFrame(merged)
                if "groups_seen" not in an:
                    an["groups_seen"] = [[g] for g in an["group"]]
                an["groups_seen"] = [gs if isinstance(gs, list) else [g] for gs, g in zip(an["groups_seen"], an["group"])]
        an["time"] = pd.to_numeric(an["time"], errors="coerce")
        an["event"] = pd.to_numeric(an["event"], errors="coerce")
        if long is not None and len(long):
            self.info["study_end"] = float(long["day"].max())
        elif an["time"].notna().any():
            self.info["study_end"] = float(an["time"].max())
        return an.reset_index(drop=True)

    # ------------------------------------------------------------ checks run at load
    def _checks(self, limit, sheet):
        an, long = self.animals, self.long
        # duplicate animal ids
        dup_ids = []
        if "source" in an and (an["source"] != "measurements").any():
            tab = an[an["source"] != "measurements"]
            dup_ids += sorted(set(tab.loc[tab["animal"].duplicated(keep=False), "animal"]))
        multi = [a for a, gs in zip(an["animal"], an["groups_seen"]) if isinstance(gs, list) and len(set(gs)) > 1]
        sd = self.info.get("same_day") or {}
        same_day, differ = sd.get("animals", []), set(sd.get("differ", []))
        bad = sorted(set(dup_ids) | set(multi) | set(same_day))
        if bad:
            parts = []
            if dup_ids:
                parts.append(f"{', '.join(dup_ids[:10])} appear more than once in the survival table")
            if multi:
                parts.append(f"{', '.join(multi[:10])} are listed in two groups")
            if same_day:
                parts.append(f"{', '.join(same_day[:10])} have two measurement rows on the same day"
                             + (f" with different values ({', '.join(sorted(differ)[:10])})" if differ else "")
                             + " (averaged so each animal counts once)")
            # ids repeated across files: usually separate populations or experiments loaded as one table
            across = []
            if dup_ids:
                rep = tab[tab["animal"].isin(dup_ids)]
                n_src = rep.groupby("animal")["source"].nunique()
                across = sorted(set(rep.loc[rep["animal"].isin(n_src[n_src > 1].index), "source"].astype(str)))
            meas = [n for n, t in self.info["tables"].items() if t["kind"] == "measurements"]
            if same_day and len(meas) > 1:
                across = sorted(set(across) | set(meas))
            self._add(Finding("survival.duplicate_id", "warn",
                              "Duplicate animal ids: " + "; ".join(parts) + ". One animal counted twice (or two "
                              "animals sharing a tag) inflates n and mixes data; resolve the ids before reporting, or "
                              "exclude the affected animals." + (
                                  f" The repeated ids come from different files ({', '.join(across)}): if each file "
                                  "is a separate population, cohort or experiment, load each file as its own dataset "
                                  "(survival_load files=[one file], dataset=<name>; reset=true discards this load) "
                                  "instead of one table." if across else ""),
                              bad, {"in_table": dup_ids, "two_groups": multi, "same_day": same_day}
                              | ({"files": across, "load_as_datasets": True} if across else {})))
        # measurements after a recorded death
        if long is not None:
            dead = an[(an["event"] == 1) & an["time"].notna()].set_index("animal")["time"]
            after = []
            for a, t in dead.items():
                if isinstance(t, pd.Series):
                    t = t.iloc[0]
                late = long[(long["animal"] == a) & (long["day"] > t + 1e-9)]
                if len(late):
                    after.append((a, float(t), sorted(late["day"].astype(float).tolist())))
            if after:
                self._add(Finding("survival.measurement_after_death", "warn",
                                  "Measurements after a recorded death: " + "; ".join(
                                      f"{a} died on day {t:g} but has measurements on day(s) "
                                      f"{', '.join(f'{x:g}' for x in days[:5])}" for a, t, days in after[:8])
                                  + ". Either the death day or these rows are wrong (a mixed-up tag, a typo in the "
                                  "date); they cannot both be right.", [a for a, _, _ in after],
                                  {"animals": {a: {"death_day": t, "days_after": d} for a, t, d in after}}))
        # body weight
        if long is not None and long["weight"].notna().any():
            lim = float(limit or WEIGHT_LOSS_LIMIT)
            over = []
            for a, sub in long.dropna(subset=["weight"]).groupby("animal"):
                w0 = sub["weight"].iloc[0]
                if w0 > 0:
                    pct = 100 * (sub["weight"] / w0 - 1)
                    k = int(np.argmin(pct.to_numpy()))
                    if pct.iloc[k] < -lim:
                        over.append((a, float(pct.iloc[k]), float(sub["day"].iloc[k])))
            if over:
                self._add(Finding("tumour.weight_loss", "warn",
                                  f"Body weight fell more than {lim:g}% below baseline in {len(over)} animal(s): "
                                  + ", ".join(f"{a} ({p:.1f}% on day {d:g})" for a, p, d in over[:10])
                                  + ". Check the humane endpoint (weight loss usually is one) and say how these animals "
                                    "are handled.", [a for a, _, _ in over],
                                  {"limit_pct": lim, "animals": {a: {"nadir_pct": _r(p, 2), "day": d} for a, p, d in over}}))
        # event coding and backwards censoring
        self._coding_checks()
        # too few animals per group
        n = an.groupby("group")["animal"].nunique()
        few = {g: int(k) for g, k in n.items() if k < MIN_ANIMALS}
        if few and len(n) > 1:
            self._add(Finding("survival.too_few_animals", "warn",
                              f"Groups with fewer than {MIN_ANIMALS} {self._subj()}: "
                              + ", ".join(f"{g} (n = {k})" for g, k in few.items())
                              + f". Medians, hazard ratios and growth comparisons from so few {self._subj()} are "
                                "imprecise; "
                                "report them with their CIs and do not over-interpret a non-significant test.",
                              [], {"n": {g: int(k) for g, k in n.items()}}))
        if sheet and self._subj() == "animals":   # ARRIVE is for animal research
            self.arrive_check(sheet)

    def _coding_checks(self):
        an = self.animals
        c = self.info.get("coding")
        if c and c.get("role") in ("event", "censor") and "2 = event" in str(c.get("rule")):
            self._add(Finding("survival.event_coding", "info",
                              f"The {c.get('column')} column is coded 1/2; it was read as R does (1 = censored, "
                              "2 = event). Confirm this before reporting.", [], {"coding": c}))
        sv = an.dropna(subset=["time", "event"])
        if len(sv) < 4 or not sv["event"].isin([0, 1]).all():
            return
        end = float(sv["time"].max())
        tol = max(1.0, 0.01 * end)
        at_end = (sv["time"] >= end - tol)
        ev, ce = sv["event"] == 1, sv["event"] == 0
        n_ev_end, n_ce_end = int((ev & at_end).sum()), int((ce & at_end).sum())
        timing = (ev.sum() >= 3 and n_ev_end >= 3 and n_ev_end / max(int(ev.sum()), 1) >= 0.5
                  and (ce.sum() == 0 or n_ce_end / max(int(ce.sum()), 1) < 0.5))
        conflicts, judged = [], 0
        for _, r in sv.iterrows():
            cls = classify_reason(r.get("reason"))
            if cls is None:
                continue
            judged += 1
            if (cls == "event") != (r["event"] == 1):
                conflicts.append(r["animal"])
        by_reason = judged >= 4 and len(conflicts) / judged >= 0.6
        if timing or by_reason:
            why = []
            if timing:
                why.append(f"{n_ev_end} of {int(ev.sum())} 'events' are at the last follow-up time ({end:g}), where "
                           f"censoring (alive at the end of the study) is expected, while "
                           f"{int(ce.sum()) - n_ce_end} of {int(ce.sum())} 'censored' {self._subj()} stop earlier")
            if by_reason:
                why.append(f"for {len(conflicts)} of {judged} {self._subj()} the reason for removal contradicts the coding "
                           "(e.g. 'end of study' coded as an event, 'humane endpoint' as censored)")
            self._add(Finding("survival.censoring_backwards", "warn",
                              "The event/censoring coding looks inverted: " + "; ".join(why) + ". If 1 means "
                              "censored in this file, every survival estimate is upside down. Confirm the coding with "
                              "the scientist; re-load with invert_event=true if it is inverted.",
                              [], {"events_at_end": n_ev_end, "events": int(ev.sum()), "censored_at_end": n_ce_end,
                                   "censored": int(ce.sum()), "reason_conflicts": conflicts[:20],
                                   "rerun_args": {"invert_event": not self.info.get("invert_event", False)},
                                   "rerun_tool": "survival_load"}))

    def arrive_check(self, sheet):
        """ARRIVE 2.0 Essential 10 items the experiment sheet does not state (info; one sheet: checked with the first
        dataset only)."""
        if self.datasets and self.current != next(iter(self.datasets)):
            return []
        t = str(sheet or "").lower()
        missing = []
        for item, pat in ARRIVE:
            if pat is None:
                ok = re.search(r"\b(mice|mouse|rats?|zebrafish|rabbits?)\b", t) and re.search(STRAINS, t) and \
                    re.search(r"\b(male|female|sex)\b", t) and re.search(r"(weeks?|wk|age|old)", t)
            else:
                ok = re.search(pat, t)
            if not ok:
                missing.append(item)
        self._drop("survival.arrive_missing")
        if missing:
            self._add(Finding("survival.arrive_missing", "info",
                              "ARRIVE 2.0 essential items the experiment sheet does not state: " + "; ".join(missing)
                              + ". A paper needs them (Percie du Sert et al. 2020); add them to the methods.",
                              [], {"missing": missing}))
        return missing

    # ------------------------------------------------------------ description
    def describe(self):
        an = self.animals
        out = {"files": self.info["tables"], "animals": int(an["animal"].nunique()), "groups": [],
               "event_coding": self.info.get("coding"), "study_end": self.info.get("study_end"),
               "time_unit": self.info.get("time_unit"), "subjects": self.info.get("subjects"),
               "units_from": self.info.get("units_from")}
        for g in self.groups():
            sub = an[an["group"] == g]
            row = {"group": g, "animals": int(len(sub))}
            if sub["event"].notna().any():
                row.update(events=int((sub["event"] == 1).sum()), censored=int((sub["event"] == 0).sum()))
            if self.long is not None:
                ls = self.long[self.long["group"] == g]
                row["measurements"] = int(len(ls))
                if ls["volume"].notna().any():
                    row["baseline_volume_mean"] = _r(sub["baseline_volume"].mean(), 1)
            out["groups"].append(row)
        if self.long is not None:
            out["measurements"] = {"rows": int(len(self.long)), "days": sorted({_r(d, 2) for d in self.long["day"]})[:40],
                                   "volume": bool(self.long["volume"].notna().any()),
                                   "volume_formula": VOLUME_FORMULAS[self.info["formula"]][0],
                                   "body_weight": bool(self.long["weight"].notna().any())}
            if self.info.get("day_zero"):
                out["measurements"]["day_zero"] = self.info["day_zero"]
        out["endpoints"] = sorted(self.endpoints)
        if self._tagged():
            out["dataset"] = self.current
            out["datasets"] = list(self.datasets)
            if self._st()["prefix"]:
                out["artifact_ids"] = (f"IDs start survival/{self._st()['prefix']}/ and tumour/{self._st()['prefix']}/"
                                       f"; pass dataset={self.current!r} to the other survival and tumour steps")
        return out

    def _store_load(self):
        an = self.animals
        prov = {"tool": "survival_load", "files": self.info["files"]}
        for g in self.groups():
            sub = an[an["group"] == g]
            gid = clean_id_part(g)
            self._num(f"survival/group/{gid}/animals", len(sub), self._subj(), f"{self._subj()} in {g}", prov)
            if sub["event"].notna().any():
                self._num(f"survival/group/{gid}/events", int((sub["event"] == 1).sum()), self._subj(),
                          f"events in {g}", prov)
        cols = [c for c in an.columns if c != "groups_seen"]
        self.store.table("survival/animals", an[cols], "one row per animal: group, time, event, reason", prov)
        if self._st()["prefix"]:      # marks survival/<dataset>/... as a dataset's results (figures, cards)
            self.store.text("survival/dataset", self.current, "dataset", prov)
        if self.long is not None:
            self.store.table("tumour/measurements", self.long.drop(columns=["event_raw", "event_role"],
                                                                    errors="ignore"),
                             "measurements per animal and day (volume from the formula)", prov)

    # ------------------------------------------------------------ Kaplan-Meier and log-rank
    def _endpoint(self, endpoint):
        ep = self.endpoints.get(endpoint)
        if ep is None:
            raise SurvivalError(f"no endpoint {endpoint!r}; endpoints are {sorted(self.endpoints)} (survival needs an "
                                "event or reason column; tumour_time_to_threshold adds threshold_<volume>)")
        return ep

    def _with_covariates(self, ep, cols):
        an = self.animals.drop_duplicates("animal").set_index("animal")
        out = ep.copy()
        for c in cols:
            if c in out.columns:
                continue
            if c not in an.columns:
                raise SurvivalError(f"no column {c!r}; columns are {[x for x in an.columns if x != 'groups_seen']}")
            out[c] = [an.loc[a, c] if a in an.index else np.nan for a in out["animal"]]
        return out

    def _group_labels(self, df, group_by):
        if group_by in (None, "", "all", "none"):
            return pd.Series(["all"] * len(df), index=df.index), "all"
        cols = [group_by] if isinstance(group_by, str) else list(group_by)
        df2 = self._with_covariates(df, [c for c in cols if c != "group"])
        if len(cols) == 1:
            v = df2[cols[0]]
            lab = v.map(lambda x: str(int(x)) if isinstance(x, float) and np.isfinite(x) and x.is_integer() else str(x))
            return lab, cols[0]
        lab = df2[cols].apply(lambda r: ", ".join(f"{c}={_fmt_level(r[c])}" for c in cols), axis=1)
        return lab, "+".join(cols)

    @_op
    def km(self, endpoint="survival", group_by="group", times=None, strata=None, conf=0.95):
        ep = self._endpoint(endpoint)
        lab, gname = self._group_labels(ep, group_by)
        ok = lab.notna() & ~lab.isin(["nan", "None"])
        if strata:
            st = self._with_covariates(ep, [strata])[strata].astype(str)
            ok &= ~st.isin(["nan", "None"])
        df = ep[ok].copy()
        df["label"] = lab[ok]
        if df.empty:
            raise SurvivalError(f"no {self._subj()} with a time and a group")
        levels = self.groups(df.rename(columns={"group": "_g", "label": "group"}))
        epid = clean_id_part(endpoint)
        prov = {"tool": "survival_km", "endpoint": endpoint, "group_by": gname, "time_unit": self._tu()}
        tu, subj = self._tu(), self._subj()
        curve_rows, cens_rows, risk_rows, groups_out = [], [], [], []
        tmax = float(df["time"].max())
        ticks = ss.nice_ticks(tmax)
        fu = {}
        for g in levels:
            sub = df[df["label"] == g]
            c = ss.km(sub["time"], sub["event"], conf)
            med, lo, hi = ss.km_quantile(c)
            gid = clean_id_part(g)
            base = f"survival/{epid}/{gid}"
            self._num(f"{base}/n", c["n"], subj, f"{subj} in {g}", prov)
            self._num(f"{base}/events", c["events"], subj, f"events in {g}", prov)
            self._num(f"{base}/median", med, tu, f"median {endpoint} in {g}", prov)
            self._num(f"{base}/median_ci_low", lo, tu, f"median 95% CI low in {g}", prov)
            self._num(f"{base}/median_ci_high", hi, tu, f"median 95% CI high in {g}", prov)
            xs, ys, los, his, marks = ss.step_points(c, sub["time"], sub["event"])
            for x, y, l, h in zip(xs, ys, los, his):
                curve_rows.append({"group": g, "time": x, "surv": y, "lower": l, "upper": h})
            for x, y in marks:
                cens_rows.append({"group": g, "time": x, "surv": y})
            for t, nr in zip(ticks, ss.risk_table(sub["time"], ticks)):
                risk_rows.append({"group": g, "time": t, "n_risk": nr})
            row = {"group": g, "n": c["n"], "events": c["events"], "median": _r(med, 2), "median_ci": [_r(lo, 2), _r(hi, 2)]}
            if times:
                at = ss.km_at(c, sub["time"], sub["event"], times)
                row["at"] = []
                for r in at:
                    tid = f"t{_fmt_level(r['time'])}"
                    self._num(f"{base}/surv/{tid}", r["surv"], "", f"survival at {r['time']:g} in {g}", prov)
                    self._num(f"{base}/surv/{tid}_ci_low", r["lower"], "", f"95% CI low at {r['time']:g} in {g}", prov)
                    self._num(f"{base}/surv/{tid}_ci_high", r["upper"], "", f"95% CI high at {r['time']:g} in {g}", prov)
                    row["at"].append({k: _r(v) for k, v in r.items()})
            fu[g] = ss.reverse_km_median(sub["time"], sub["event"])
            self._num(f"{base}/median_followup", fu[g], tu, f"median follow-up (reverse KM) in {g}", prov)
            row["median_followup"] = _r(fu[g], 2)
            groups_out.append(row)
        self.store.table(f"survival/{epid}/curve", pd.DataFrame(curve_rows), f"Kaplan-Meier curves ({endpoint})", prov)
        self.store.table(f"survival/{epid}/censored", pd.DataFrame(cens_rows, columns=["group", "time", "surv"]),
                         f"censoring marks ({endpoint})", prov)
        self.store.table(f"survival/{epid}/risk", pd.DataFrame(risk_rows), f"numbers at risk ({endpoint})", prov)
        self.store.text(f"survival/{epid}/group_by", gname, "grouping of the curves", prov)
        out = {"endpoint": endpoint, "group_by": gname, "time_unit": tu, "subjects": subj, "groups": groups_out,
               "risk_table": {"times": ticks, **{g: [r["n_risk"] for r in risk_rows if r["group"] == g] for g in levels}},
               "artifact_prefix": f"survival/{epid}/"}
        self.results.setdefault("km", {})[endpoint] = {"group_by": gname, "levels": levels, "times": list(times or [])}
        # checks: too few events, follow-up that differs
        few = {g: r["events"] for g, r in zip(levels, groups_out) if r["events"] < MIN_EVENTS}
        self.findings = [f for f in self.findings if not (f.code == "survival.too_few_events"
                                                          and f.samples == [endpoint])]
        if few and len(levels) > 1:
            self._add(Finding("survival.too_few_events", "warn",
                              f"{endpoint}: groups with fewer than {MIN_EVENTS} events: "
                              + ", ".join(f"{g} ({k})" for g, k in few.items())
                              + ". With so few events the median may not be reached and the log-rank test has little "
                                "power; report the curves and numbers at risk rather than a single median.",
                              [endpoint], {"endpoint": endpoint, "events": {r["group"]: r["events"] for r in groups_out}}))
        fin = {g: v for g, v in fu.items() if np.isfinite(v)}
        if len(fin) > 1:
            for g, v in fin.items():
                others = [x for h, x in fin.items() if h != g]
                ref = float(np.median(others))
                if ref > 0 and v / ref < FOLLOWUP_RATIO:
                    self._add(Finding("survival.followup_differs", "warn",
                                      f"{endpoint}: {g} was followed for less time than the other groups (median "
                                      f"follow-up {v:g} vs {ref:g} {tu}, reverse Kaplan-Meier). Late differences "
                                      "between the curves are then not comparable; check whether the group was "
                                      f"censored early (study stopped, {subj} moved) and restrict comparisons to the "
                                      "shared follow-up.", [g], {"endpoint": endpoint, "median_followup": _r(v, 2),
                                                                 "others": _r(ref, 2)}))
        if len(levels) >= 2:
            out["logrank"] = self._logrank(df, levels, endpoint, strata, prov)
        return out

    def _logrank(self, df, levels, endpoint, strata, prov):
        epid = clean_id_part(endpoint)
        st = self._with_covariates(df, [strata])[strata].astype(str).to_numpy() if strata else None
        lr = ss.logrank(df["time"], df["event"], df["label"], strata=st, order=levels)
        base = f"survival/{epid}/logrank"
        lab = "stratified log-rank" if strata else "log-rank"
        self._num(f"{base}/chisq", lr["chisq"], "", f"{lab} chi-square ({endpoint})", prov)
        self._num(f"{base}/df", lr["df"], "", f"{lab} degrees of freedom", prov)
        self._num(f"{base}/p", lr["p"], "", f"{lab} p ({endpoint})", prov)
        self.store.text(f"{base}/test", lab + (f" (strata: {strata})" if strata else ""), "test", prov)
        for r in lr["groups"]:
            gid = clean_id_part(r["group"])
            self._num(f"{base}/{gid}/observed", r["observed"], "events", f"observed events in {r['group']}", prov)
            self._num(f"{base}/{gid}/expected", r["expected"], "events", f"expected events in {r['group']}", prov)
        out = {"test": lab, "chisq": _r(lr["chisq"]), "df": lr["df"], "p": _r(lr["p"], 6),
               "groups": [{k: (_r(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in lr["groups"]]}
        if lr.get("note"):
            out["note"] = lr["note"]
        if len(levels) > 2:
            pairs, ps = [], []
            for i in range(len(levels)):
                for j in range(i + 1, len(levels)):
                    m = df["label"].isin([levels[i], levels[j]])
                    sub_st = st[m.to_numpy()] if st is not None else None
                    r = ss.logrank(df.loc[m, "time"], df.loc[m, "event"], df.loc[m, "label"], strata=sub_st,
                                   order=[levels[i], levels[j]])
                    pairs.append((levels[i], levels[j], r["chisq"]))
                    ps.append(r["p"])
            adj = _holm(ps)
            out["pairwise"] = []
            for (a, b, chi), p, pa in zip(pairs, ps, adj):
                pid = f"{clean_id_part(b)}_vs_{clean_id_part(a)}"
                self._num(f"{base}/pairwise/{pid}/p", p, "", f"log-rank p ({b} vs {a})", prov)
                self._num(f"{base}/pairwise/{pid}/p_holm", pa, "", f"Holm-adjusted log-rank p ({b} vs {a})", prov)
                out["pairwise"].append({"contrast": f"{b} vs {a}", "chisq": _r(chi), "p": _r(p, 6), "p_holm": _r(pa, 6)})
        return out

    # ------------------------------------------------------------ restricted mean survival time
    @_op
    def rmst(self, endpoint="survival", tau=None, group_by="group", reference=None, conf=0.95):
        """Restricted mean survival time up to tau per group (area under the KM curve, Greenwood-type SE) and each
        group against the reference: difference and ratio with CIs and z-test p (Holm across contrasts when there
        are several). tau defaults to the smallest of the groups' largest follow-up times (as survRM2)."""
        ep = self._endpoint(endpoint)
        lab, gname = self._group_labels(ep, group_by)
        ok = lab.notna() & ~lab.isin(["nan", "None"]) & ep["time"].notna()
        df = ep[ok].copy()
        df["label"] = lab[ok]
        if df.empty:
            raise SurvivalError(f"no {self._subj()} with a time and a group")
        levels = self.groups(df.rename(columns={"group": "_g", "label": "group"}))
        if reference not in (None, ""):
            ref = next((g for g in levels if str(g) == str(reference) or clean_id_part(g) == clean_id_part(reference)),
                       None)
            if ref is None:
                raise SurvivalError(f"no group {reference!r}; groups are {levels}")
            levels = [ref] + [g for g in levels if g != ref]
        tu, subj = self._tu(), self._subj()
        last = {g: float(df.loc[df["label"] == g, "time"].max()) for g in levels}
        default_tau = min(last.values())
        if tau in (None, "", "auto"):
            tau_v, rule = default_tau, "the shortest of the groups' longest follow-up times"
        else:
            tau_v, rule = float(tau), "given"
            if not tau_v > 0:
                raise SurvivalError("tau must be a time above 0")
            beyond = []
            for g in levels:
                if tau_v > last[g]:
                    c = ss.km(df.loc[df["label"] == g, "time"], df.loc[df["label"] == g, "event"])
                    if not (len(c["surv"]) and c["surv"][-1] <= 0):      # the curve is not known past the last time
                        beyond.append(f"{g} (last time {last[g]:g})")
            if beyond:
                raise SurvivalError(f"tau = {tau_v:g} {tu} is past the follow-up of {', '.join(beyond)}: the curve is "
                                    f"not estimated there. Use tau <= {default_tau:g} (the default)")
        epid = clean_id_part(endpoint)
        base = f"survival/{epid}/rmst"
        prov = {"tool": "survival_rmst", "endpoint": endpoint, "group_by": gname, "time_unit": tu, "tau": tau_v,
                "reference": levels[0]}
        self._num(f"{base}/tau", tau_v, tu, f"RMST horizon tau ({endpoint}; {rule})", prov)
        res = {}
        for g in levels:
            sub = df[df["label"] == g]
            r = ss.rmst(sub["time"], sub["event"], tau_v, conf)
            res[g] = r
            b = f"{base}/{clean_id_part(g)}"
            self._num(f"{b}/rmst", r["rmst"], tu, f"restricted mean {endpoint} up to {tau_v:g} {tu} in {g}", prov)
            self._num(f"{b}/se", r["se"], tu, f"RMST standard error in {g}", prov)
            self._num(f"{b}/ci_low", r["ci_low"], tu, f"RMST 95% CI low in {g}", prov)
            self._num(f"{b}/ci_high", r["ci_high"], tu, f"RMST 95% CI high in {g}", prov)
            self._num(f"{b}/n_risk_tau", r["n_risk_tau"], subj, f"{subj} still at risk at tau in {g}", prov)
        ref = levels[0]
        contrasts = {g: ss.rmst_contrast(res[ref], res[g], conf) for g in levels[1:]}
        adj = dict(zip(contrasts, _holm([c["p"] for c in contrasts.values()]))) if len(contrasts) > 1 else {}
        rows = []
        for g in levels:
            r = res[g]
            row = {"endpoint": endpoint, "group": g, "reference": ref, "tau": tau_v, "n": r["n"],
                   "events": r["events_by_tau"], "n_risk_tau": r["n_risk_tau"], "rmst": r["rmst"], "se": r["se"],
                   "ci_low": r["ci_low"], "ci_high": r["ci_high"]}
            c = contrasts.get(g)
            if c is not None:
                cid = f"{base}/{clean_id_part(g)}_vs_{clean_id_part(ref)}"
                lab_c = f"{g} vs {ref}"
                self._num(f"{cid}/diff", c["diff"], tu, f"RMST difference ({lab_c}, up to {tau_v:g} {tu})", prov)
                self._num(f"{cid}/diff_ci_low", c["diff_ci_low"], tu, f"RMST difference 95% CI low ({lab_c})", prov)
                self._num(f"{cid}/diff_ci_high", c["diff_ci_high"], tu, f"RMST difference 95% CI high ({lab_c})", prov)
                self._num(f"{cid}/p", c["p"], "", f"RMST difference z-test p ({lab_c})", prov)
                self._num(f"{cid}/ratio", c["ratio"], "", f"RMST ratio ({lab_c})", prov)
                self._num(f"{cid}/ratio_ci_low", c["ratio_ci_low"], "", f"RMST ratio 95% CI low ({lab_c})", prov)
                self._num(f"{cid}/ratio_ci_high", c["ratio_ci_high"], "", f"RMST ratio 95% CI high ({lab_c})", prov)
                self._num(f"{cid}/ratio_p", c["ratio_p"], "", f"RMST ratio z-test p ({lab_c})", prov)
                if g in adj:
                    self._num(f"{cid}/p_holm", adj[g], "", f"Holm-adjusted RMST difference p ({lab_c})", prov)
                row.update({k: c[k] for k in ("diff", "diff_ci_low", "diff_ci_high", "p", "ratio", "ratio_ci_low",
                                              "ratio_ci_high", "ratio_p")})
                if g in adj:
                    row["p_holm"] = adj[g]
            rows.append(row)
        self.store.table(f"{base}/table", pd.DataFrame(rows), f"restricted mean survival time ({endpoint})", prov)
        self.store.text(f"{base}/test", "restricted mean survival time (area under the Kaplan-Meier curve, "
                                         "Greenwood-type variance; z-tests)", "test", prov)
        self.results.setdefault("rmst", {})[endpoint] = {"tau": tau_v, "levels": levels, "reference": ref}
        out = {"endpoint": endpoint, "tau": _r(tau_v), "tau_rule": rule, "time_unit": tu, "reference": ref,
               "groups": [{"group": g, "rmst": _r(res[g]["rmst"]), "se": _r(res[g]["se"]),
                           "ci": [_r(res[g]["ci_low"]), _r(res[g]["ci_high"])], "n_risk_tau": res[g]["n_risk_tau"]}
                          for g in levels],
               "contrasts": [{"contrast": f"{g} vs {ref}", "diff": _r(c["diff"]),
                              "diff_ci": [_r(c["diff_ci_low"]), _r(c["diff_ci_high"])], "p": _r(c["p"], 6),
                              "ratio": _r(c["ratio"]), "ratio_ci": [_r(c["ratio_ci_low"]), _r(c["ratio_ci_high"])]}
                             | ({"p_holm": _r(adj[g], 6)} if g in adj else {}) for g, c in contrasts.items()],
               "artifact_prefix": f"{base}/",
               "note": (f"RMST is the mean time free of the event over the first {tau_v:g} {tu}; it does not need "
                        "proportional hazards. Choose tau before looking at the results; few "
                        f"{subj} at risk near tau make the estimate unstable.")}
        return out

    # ------------------------------------------------------------ Cox
    @_op
    def cox(self, endpoint="survival", covariates=None, reference=None, strata=None, categorical=None,
            ph_transform="km", name=None):
        ep = self._endpoint(endpoint)
        covariates = list(covariates or ["group"])
        df = self._with_covariates(ep, [c for c in covariates if c != "group"] + ([strata] if strata else []))
        need = covariates + ([strata] if strata else [])
        for c in need:
            if df[c].dtype == object:
                df.loc[df[c].astype(str).isin(["nan", "None", ""]), c] = np.nan
        df = df.dropna(subset=need + ["time", "event"]).reset_index(drop=True)
        if df.empty:
            raise SurvivalError(f"no {self._subj()} with all covariates present")
        ref = dict(reference or {}) if isinstance(reference, dict) else ({"group": reference} if reference else {})
        if "group" in covariates and "group" not in ref:
            ctrl = control_of(df["group"].unique())
            if ctrl:
                ref["group"] = ctrl
        cats = set(categorical or []) | {"group"}
        # a level with no events has an infinite log HR (monotone likelihood): its animals are left out of the model
        # and its HR is reported as not estimable; a reference level with no events leaves nothing to compare with
        bad, dropped = {}, []
        _, _, _, lv_all = ss.design(df, covariates, categorical=cats, reference=ref)
        for term, lv in lv_all.items():
            evs = {x: int(df.loc[df[term].astype(str) == x, "event"].sum()) for x in lv}
            if evs.get(lv[0], 0) == 0:
                raise SurvivalError(f"the reference level {lv[0]!r} of {term} has no events, so no hazard ratio can be "
                                    f"estimated against it; choose another reference (reference={{'{term}': ...}}, "
                                    f"levels {lv}) or report the log-rank test")
            for x in lv[1:]:
                if evs.get(x, 0) == 0:
                    bad[f"{term}={x}"] = f"no events in {x}: left out of the model"
                    dropped.append((term, x))
        if dropped:
            keep = np.ones(len(df), bool)
            for term, x in dropped:
                keep &= df[term].astype(str).to_numpy() != x
            df = df[keep].reset_index(drop=True)
        X, names, terms, levels = ss.design(df, covariates, categorical=cats, reference=ref)
        if X.shape[1] == 0:
            raise SurvivalError("no covariate to model" + (f" ({'; '.join(bad.values())})" if bad else ""))
        if np.linalg.matrix_rank(X) < X.shape[1]:
            raise SurvivalError(f"the covariates are collinear (model matrix columns {names}); drop one")
        try:
            res = ss.cox(df["time"], df["event"], X, names, strata=df[strata] if strata else None)
        except np.linalg.LinAlgError as e:
            raise SurvivalError(f"the Cox model could not be fitted ({e}): too few events for these covariates") from None
        for nm in bad:                        # the left-out levels, as rows of their own
            names = names + [nm]
            for k in ("hr", "hr_low", "hr_high", "p", "coef", "se"):
                res[k] = np.r_[np.asarray(res[k], float), np.nan]
        try:
            fitted = len(res["coef"]) - len(bad)
            z = ss.zph(df["time"], df["event"], X, np.asarray(res["coef"][:fitted], float), terms,
                       strata=df[strata] if strata else None, transform=ph_transform, cov=res["cov"])
        except np.linalg.LinAlgError:
            z = {"transform": ph_transform, "terms": {t: {"chisq": float("nan"), "df": len(i), "p": float("nan")}
                                                      for t, i in terms.items()},
                 "global": {"chisq": float("nan"), "df": X.shape[1], "p": float("nan")}}
        epid = clean_id_part(endpoint)
        mname = clean_id_part(name or "_".join(covariates))
        base = f"survival/{epid}/cox/{mname}"
        prov = {"tool": "survival_cox", "endpoint": endpoint, "covariates": covariates, "strata": strata,
                "reference": ref, "ties": "efron"}
        rows, out_terms = [], []
        for j, nm in enumerate(names):
            tid = clean_id_part(nm)
            for k, unit, lab in (("hr", "", "hazard ratio"), ("hr_ci_low", "", "HR 95% CI low"),
                                 ("hr_ci_high", "", "HR 95% CI high"), ("p", "", "Wald p"), ("coef", "", "log HR"),
                                 ("se", "", "SE of log HR")):
                val = {"hr": res["hr"], "hr_ci_low": res["hr_low"], "hr_ci_high": res["hr_high"], "p": res["p"],
                       "coef": res["coef"], "se": res["se"]}[k][j]
                self._num(f"{base}/{tid}/{k}", val, unit, f"{lab} ({nm}" + (f" vs {_ref_text(nm, levels)}"
                                                                         if "=" in nm else "") + ")", prov)
            label = nm if "=" not in nm else f"{nm.split('=', 1)[1]} vs {_ref_text(nm, levels)}"
            rows.append({"term": nm, "label": label, "hr": res["hr"][j], "lo": res["hr_low"][j],
                         "hi": res["hr_high"][j], "p": res["p"][j], "coef": res["coef"][j], "se": res["se"][j],
                         "note": bad.get(nm, "")})
            out_terms.append({"term": nm, "hr": _r(res["hr"][j]), "ci": [_r(res["hr_low"][j]), _r(res["hr_high"][j])],
                              "p": _r(res["p"][j], 6), "coef": _r(res["coef"][j]), "se": _r(res["se"][j])}
                             | ({"not_estimable": bad[nm]} if nm in bad else {}))
            if nm in bad:
                self.store.text(f"{base}/{tid}/status", f"not estimable ({bad[nm]})", "hazard ratio status", prov)
        tab = pd.DataFrame(rows)
        tab["n"], tab["events"] = res["n"], res["events"]
        self.store.table(f"{base}/table", tab, f"Cox model {mname} ({endpoint}): hazard ratios", prov)
        for k in ("lrt", "wald", "score"):
            self._num(f"{base}/{k}/chisq", res[k]["chisq"], "", f"{k} test chi-square", prov)
            self._num(f"{base}/{k}/p", res[k]["p"], "", f"{k} test p", prov)
        self._num(f"{base}/concordance", res["concordance"], "", "Harrell's concordance", prov)
        self._num(f"{base}/n", res["n"], self._subj(), f"{self._subj()} in the model", prov)
        self._num(f"{base}/events", res["events"], self._subj(), "events in the model", prov)
        zprov = {**prov, "tool": "survival_cox (proportional hazards)", "transform": ph_transform}
        zout = {"transform": ph_transform, "terms": {}, "global": {}}
        for term, v in z["terms"].items():
            tid = clean_id_part(term)
            self._num(f"{base}/zph/{tid}/chisq", v["chisq"], "", f"PH test chi-square ({term})", zprov)
            self._num(f"{base}/zph/{tid}/p", v["p"], "", f"PH test p ({term})", zprov)
            zout["terms"][term] = {"chisq": _r(v["chisq"]), "df": v["df"], "p": _r(v["p"], 6)}
        self._num(f"{base}/zph/global/chisq", z["global"]["chisq"], "", "PH test global chi-square", zprov)
        self._num(f"{base}/zph/global/p", z["global"]["p"], "", "PH test global p", zprov)
        zout["global"] = {"chisq": _r(z["global"]["chisq"]), "df": z["global"]["df"], "p": _r(z["global"]["p"], 6)}
        if "residuals" in z:
            r = z["residuals"].rename(columns={f"c{j}": nm for j, nm in enumerate(names)})
            self.store.table(f"{base}/schoenfeld", r, "scaled Schoenfeld residuals", zprov)
        self.results.setdefault("cox", {})[f"{endpoint}/{mname}"] = {"base": base, "levels": levels}
        # checks
        viol = {t: v for t, v in z["terms"].items() if v["p"] < 0.05}
        code = "survival.ph_violated"
        if viol or z["global"]["p"] < 0.05:   # (NaN p when a term is not estimable: no finding from it)
            self._add(Finding(code, "warn",
                              f"Proportional hazards look violated in the Cox model {mname} ({endpoint}): "
                              + (", ".join(f"{t} (p = {v['p']:.3g})" for t, v in viol.items()) or "")
                              + f"{'; ' if viol else ''}global p = {z['global']['p']:.3g} (score test on Schoenfeld "
                                f"residuals, {ph_transform} time). A single hazard ratio then averages an effect that "
                                "changes over follow-up: show the Kaplan-Meier curves, consider a stratified model or "
                                "time-split HRs, and say so in the report.",
                              [mname], {"endpoint": endpoint, "terms": zout["terms"], "global": zout["global"]}))
        else:
            self.findings = [f for f in self.findings if not (f.code == code and f.samples == [mname])]
        epv = res["events"] / max(X.shape[1], 1)
        if epv < COX_EPV:
            self._add(Finding("survival.cox_few_events", "warn",
                              f"The Cox model {mname} has {res['events']} events for {X.shape[1]} coefficient(s) "
                              f"({epv:.1f} per coefficient, fewer than {COX_EPV}); its hazard ratios may be biased and "
                              "their CIs too narrow. Use fewer covariates or report the log-rank test.",
                              [mname], {"events": res["events"], "coefficients": X.shape[1]}))
        return {"model": mname, "endpoint": endpoint, "n": res["n"], "events": res["events"], "terms": out_terms,
                "reference": ref, "tests": {k: {kk: _r(vv, 6) for kk, vv in res[k].items()} for k in ("lrt", "wald",
                                                                                                      "score")},
                "concordance": _r(res["concordance"]), "proportional_hazards": zout, "artifact_prefix": base + "/"}

    # ------------------------------------------------------------ tumour growth
    def _vol(self, until_day=None):
        self._need("long")
        L = self.long.dropna(subset=["volume"]).copy()
        if until_day is not None:
            L = L[L["day"] <= float(until_day) + 1e-9]
        return L

    def _baseline(self, L, baseline_day=None, tol=1.0):
        out = {}
        for a, sub in L.groupby("animal"):
            if baseline_day is None:
                r = sub.iloc[0]
            else:
                d = (sub["day"] - float(baseline_day)).abs()
                if d.min() > tol:
                    continue
                r = sub.loc[d.idxmin()]
            out[a] = (float(r["day"]), float(r["volume"]))
        return out

    def _floor(self, L):
        pos = L.loc[L["volume"] > 0, "volume"]
        return float(pos.min()) / 2 if len(pos) else 1.0

    @_op
    def growth(self, baseline_day=None, until_day=None, best_from_day=None):
        L = self._vol(until_day)
        base = self._baseline(L, baseline_day)
        L = L[L["animal"].isin(base)].copy()
        L["baseline"] = L["animal"].map(lambda a: base[a][1])
        L["rel_volume"] = np.where(L["baseline"] > 0, L["volume"] / L["baseline"], np.nan)
        an = self.animals.drop_duplicates("animal").set_index("animal")
        end = float(L["day"].max())
        levels = self.groups(L.rename(columns={}))
        prov = {"tool": "tumour_growth", "baseline_day": baseline_day, "until_day": until_day}
        # the two views of the group mean per day
        rows = []
        dropouts = {}
        for g in levels:
            sub = L[L["group"] == g]
            animals = list(dict.fromkeys(sub["animal"]))
            days = sorted(sub["day"].unique())
            last = sub.groupby("animal")["day"].max()
            gend = float(sub["day"].max())        # animals that stopped while others of the group went on
            removed = [a for a in animals if last[a] < gend - 1e-9]
            if removed:
                dropouts[g] = {"animals": removed, "n": len(animals),
                               "first_day": float(min(last[a] for a in removed)),
                               "reasons": {a: (an.loc[a, "reason"] if a in an.index else "") for a in removed}}
            for d in days:
                av = sub[sub["day"] == d]
                vals, rel = av["volume"].to_numpy(float), av["rel_volume"].to_numpy(float)
                rows.append({"group": g, "day": d, "view": "available", "n": len(vals), "n_total": len(animals),
                             "n_animals": len(animals),
                             **_msem(vals, "volume"), **_msem(rel, "rel")})
                lo = []
                for a in animals:
                    s = sub[(sub["animal"] == a) & (sub["day"] <= d + 1e-9)]
                    if len(s):
                        lo.append((float(s["volume"].iloc[-1]), float(s["rel_volume"].iloc[-1])))
                lv = np.array([x[0] for x in lo]) if lo else np.array([])
                lr = np.array([x[1] for x in lo]) if lo else np.array([])
                rows.append({"group": g, "day": d, "view": "locf", "n": len(lv), "n_total": len(animals),
                             "n_animals": len(animals),
                             **_msem(lv, "volume"), **_msem(lr, "rel")})
        summ = pd.DataFrame(rows)
        self.store.table("tumour/growth/summary", summ, "tumour volume per group and day: available animals and last "
                                                        "observation carried forward", prov)
        keep = ["animal", "group", "day", "volume", "rel_volume", "length", "width", "weight"]
        A = L[keep].copy()
        A["removed_early"] = A["animal"].map(lambda a: any(a in v["animals"] for v in dropouts.values()))
        self.store.table("tumour/growth/animals", A, "volume per animal and day", prov)
        out = {"groups": [], "study_end": end, "volume_formula": VOLUME_FORMULAS[self.info["formula"]][0],
               "views": "available = animals still measured that day; locf = last observation carried forward"}
        for g in levels:
            gid = clean_id_part(g)
            s_av = summ[(summ["group"] == g) & (summ["view"] == "available")]
            s_lo = summ[(summ["group"] == g) & (summ["view"] == "locf")]
            if s_av.empty:
                continue
            ld = float(s_av["day"].max())
            a_last, l_last = s_av.iloc[-1], s_lo.iloc[-1]
            self._num(f"tumour/group/{gid}/volume_last_available", a_last["volume_mean"], "mm3",
                      f"mean volume on day {ld:g}, animals still measured ({g})", prov)
            self._num(f"tumour/group/{gid}/volume_last_locf", l_last["volume_mean"], "mm3",
                      f"mean volume on day {ld:g}, last observation carried forward ({g})", prov)
            self._num(f"tumour/group/{gid}/n_last_available", a_last["n"], "animals", f"animals measured on day {ld:g}",
                      prov)
            self._num(f"tumour/group/{gid}/n_animals", a_last["n_animals"], "animals",
                      f"animals in {g} (with a baseline volume; dropouts included)", prov)
            out["groups"].append({"group": g, "animals": int(a_last["n_total"]),
                                  "n_animals_id": f"tumour/group/{gid}/n_animals", "last_day": ld,
                                  "mean_volume_last_day": {"available": _r(a_last["volume_mean"], 1),
                                                           "available_n": int(a_last["n"]),
                                                           "locf": _r(l_last["volume_mean"], 1)}})
        # dropouts: flag, never silently average survivors
        self._drop("tumour.dropout_bias")
        if dropouts:
            parts, removed_all = [], []
            for g, v in dropouts.items():
                s_av = summ[(summ["group"] == g) & (summ["view"] == "available")]
                s_lo = summ[(summ["group"] == g) & (summ["view"] == "locf")]
                diff = (s_av.iloc[-1]["volume_mean"] / s_lo.iloc[-1]["volume_mean"] - 1) * 100 \
                    if len(s_lo) and s_lo.iloc[-1]["volume_mean"] else float("nan")
                hum = sum(1 for a in v["animals"] if HUMANE.search(str(v["reasons"].get(a, ""))))
                gend = float(s_av["day"].max())
                parts.append(f"{g}: {len(v['animals'])} of {v['n']} removed before day {gend:g} (from day "
                             f"{v['first_day']:g}{f'; {hum} at a humane endpoint' if hum else ''}); on the last day "
                             f"the mean of the remaining animals is {diff:+.0f}% vs carrying their last volume forward")
                removed_all += v["animals"]
            self._add(Finding("tumour.dropout_bias", "warn",
                              "Animals left the study early, so the late group means are over the animals that remain "
                              "(usually the smaller tumours): " + "; ".join(parts) + ". Both views are stored "
                              "(tumour/growth/summary: 'available' with n per day, and 'locf'); report which one a "
                              "number uses, and prefer the mixed model, growth rates or time to threshold for late "
                              "comparisons.", removed_all,
                              {"groups": {g: {k: v[k] for k in ("animals", "n", "first_day")} for g, v in dropouts.items()}}))
            out["dropouts"] = {g: {"removed": v["animals"], "of": v["n"], "from_day": v["first_day"]}
                               for g, v in dropouts.items()}
        # randomisation: starting volumes
        out["baseline"] = self._baseline_check(L, levels, prov)
        # per-animal growth rates
        out["growth_rates"] = self._rates(L, levels, prov)
        # waterfall: best response
        out["best_response"] = self._waterfall(L, levels, best_from_day, prov)
        # body weight
        if self.long["weight"].notna().any():
            out["body_weight"] = self._weights(until_day, levels)
        self.results["growth"] = {"levels": levels, "end": end}
        return out

    def _baseline_check(self, L, levels, prov):
        b = L.groupby("animal").first()
        out = {}
        logs = {}
        for g in levels:
            v = b.loc[b["group"] == g, "baseline"].to_numpy(float)
            gid = clean_id_part(g)
            self._num(f"tumour/baseline/{gid}/mean", np.mean(v) if len(v) else np.nan, "mm3", f"starting volume ({g})",
                      prov)
            self._num(f"tumour/baseline/{gid}/sd", np.std(v, ddof=1) if len(v) > 1 else np.nan, "mm3",
                      f"SD of starting volume ({g})", prov)
            out[g] = {"mean": _r(np.mean(v), 1) if len(v) else None, "sd": _r(np.std(v, ddof=1), 1) if len(v) > 1 else None,
                      "n": int(len(v))}
            pos = v[v > 0]
            if len(pos):
                logs[g] = np.log(pos)
        test = None
        usable = {g: v for g, v in logs.items() if len(v) >= 2}
        if len(usable) == 2:
            a, c = usable.values()
            test = ("Welch t-test on log starting volume", float(sps.ttest_ind(a, c, equal_var=False).pvalue))
        elif len(usable) > 2:
            test = ("one-way ANOVA on log starting volume", float(sps.f_oneway(*usable.values()).pvalue))
        gm = {g: float(np.exp(v.mean())) for g, v in logs.items()}
        ratio = max(gm.values()) / min(gm.values()) if len(gm) > 1 and min(gm.values()) > 0 else float("nan")
        if test:
            self._num("tumour/baseline/p", test[1], "", test[0], prov)
            self.store.text("tumour/baseline/test", test[0], "randomisation check", prov)
        self._num("tumour/baseline/ratio", ratio, "", "largest / smallest group geometric mean starting volume", prov)
        self._drop("tumour.unequal_baseline")
        if (test and test[1] < 0.05) or (np.isfinite(ratio) and ratio > BASELINE_RATIO):
            hi, lo = max(gm, key=gm.get), min(gm, key=gm.get)
            self._add(Finding("tumour.unequal_baseline", "warn",
                              f"Starting tumour volumes differ between groups (randomisation check): {hi} starts at "
                              f"{gm[hi]:.0f} mm³ and {lo} at {gm[lo]:.0f} mm³ (geometric means, ratio {ratio:.2f}"
                              + (f"; {test[0]}, p = {test[1]:.3g}" if test else "") + "). Growth and TGI comparisons "
                              "are confounded by the starting size: report relative volumes or growth rates, adjust "
                              "for the starting volume, and say how animals were randomised.", [],
                              {"geometric_means": {g: _r(v, 1) for g, v in gm.items()}, "ratio": _r(ratio),
                               "p": _r(test[1], 6) if test else None}))
        return {"groups": out, "test": test[0] if test else None, "p": _r(test[1], 6) if test else None,
                "ratio": _r(ratio)}

    def _rates(self, L, levels, prov, start_day=None, end_day=None):
        fl = self._floor(L)
        rows = []
        for a, sub in L.groupby("animal"):
            s = sub
            if start_day is not None:
                s = s[s["day"] >= float(start_day) - 1e-9]
            if end_day is not None:
                s = s[s["day"] <= float(end_day) + 1e-9]
            if len(s) < 3 or s["day"].nunique() < 3:
                continue
            y = np.log(np.maximum(s["volume"].to_numpy(float), fl))
            x = s["day"].to_numpy(float)
            fit = sps.linregress(x, y)
            rows.append({"animal": a, "group": s["group"].iloc[0], "rate": float(fit.slope),
                         "doubling_time": float(math.log(2) / fit.slope) if fit.slope > 0 else float("nan"),
                         "r2": float(fit.rvalue ** 2), "points": int(len(s))})
        R = pd.DataFrame(rows)
        if R.empty:
            return None
        aprov = {**prov, "tool": "tumour_growth (log-linear rates)"}
        for _, r in R.iterrows():
            aid = clean_id_part(r["animal"])
            self._num(f"tumour/animal/{aid}/growth_rate", r["rate"], "per day", f"log-linear growth rate ({r['animal']})",
                      aprov)
            self._num(f"tumour/animal/{aid}/doubling_time", r["doubling_time"], "days", f"doubling time ({r['animal']})",
                      aprov)
        self.store.table("tumour/growth/rates", R, "per-animal log-linear growth rates", aprov)
        out = {}
        for g in levels:
            v = R.loc[R["group"] == g, "rate"].to_numpy(float)
            if not len(v):
                continue
            gid = clean_id_part(g)
            m = float(np.mean(v))
            self._num(f"tumour/group/{gid}/growth_rate_mean", m, "per day", f"mean growth rate ({g})", aprov)
            self._num(f"tumour/group/{gid}/growth_rate_sd", float(np.std(v, ddof=1)) if len(v) > 1 else np.nan,
                      "per day", f"SD of growth rate ({g})", aprov)
            self._num(f"tumour/group/{gid}/doubling_time", math.log(2) / m if m > 0 else np.nan, "days",
                      f"doubling time at the mean rate ({g})", aprov)
            out[g] = {"mean": _r(m, 5), "sd": _r(np.std(v, ddof=1), 5) if len(v) > 1 else None, "n": int(len(v)),
                      "doubling_time": _r(math.log(2) / m, 2) if m > 0 else None}
        return {"per_group": out, "value_id": "tumour/animal/{sample}/growth_rate",
                "note": "compare groups with compare_groups(value_id='tumour/animal/{sample}/growth_rate')"}

    def _waterfall(self, L, levels, best_from_day, prov):
        rows = []
        for a, sub in L.groupby("animal"):
            b0 = float(sub["baseline"].iloc[0])
            d0 = float(sub["day"].iloc[0])
            s = sub[sub["day"] > (float(best_from_day) if best_from_day is not None else d0) + 1e-9]
            if s.empty or b0 <= 0:
                continue
            pct = 100 * (s["volume"].to_numpy(float) / b0 - 1)
            k = int(np.argmin(pct))
            rows.append({"animal": a, "group": sub["group"].iloc[0], "best_pct": float(pct[k]),
                         "day": float(s["day"].iloc[k])})
        W = pd.DataFrame(rows)
        if W.empty:
            return None
        wprov = {**prov, "tool": "tumour_growth (best response)"}
        for _, r in W.iterrows():
            self._num(f"tumour/animal/{clean_id_part(r['animal'])}/best_response_pct", r["best_pct"], "%",
                      f"best response, % change from baseline ({r['animal']})", wprov)
        self.store.table("tumour/waterfall", W.sort_values("best_pct", ascending=False), "best response per animal",
                         wprov)
        return {g: {"median_best_pct": _r(W.loc[W["group"] == g, "best_pct"].median(), 1),
                    "regressions": int((W.loc[W["group"] == g, "best_pct"] < 0).sum()),
                    "n": int((W["group"] == g).sum())} for g in levels if (W["group"] == g).any()}

    def _weights(self, until_day, levels):
        L = self.long.dropna(subset=["weight"]).copy()
        if until_day is not None:
            L = L[L["day"] <= float(until_day) + 1e-9]
        L["w0"] = L.groupby("animal")["weight"].transform("first")
        L["pct"] = 100 * (L["weight"] / L["w0"] - 1)
        prov = {"tool": "tumour_growth (body weight)"}
        rows = []
        for (g, d), sub in L.groupby(["group", "day"]):
            v = sub["pct"].to_numpy(float)
            rows.append({"group": g, "day": d, "n": len(v), **_msem(v, "pct")})
        self.store.table("tumour/weight/summary", pd.DataFrame(rows), "body weight change from baseline (%)", prov)
        nad = L.groupby("animal").agg(group=("group", "first"), nadir=("pct", "min"))
        out = {}
        for a, r in nad.iterrows():
            self._num(f"tumour/animal/{clean_id_part(a)}/weight_nadir_pct", r["nadir"], "%",
                      f"largest body-weight loss from baseline ({a})", prov)
        for g in levels:
            v = nad.loc[nad["group"] == g, "nadir"].to_numpy(float)
            if len(v):
                gid = clean_id_part(g)
                self._num(f"tumour/group/{gid}/weight_nadir_mean_pct", float(np.mean(v)), "%",
                          f"mean largest weight loss ({g})", prov)
                out[g] = {"mean_nadir_pct": _r(np.mean(v), 2), "worst_pct": _r(np.min(v), 2),
                          f"over_{self.info['weight_limit']:g}pct": int((v < -self.info["weight_limit"]).sum())}
        return out

    # ------------------------------------------------------------ TGI
    @_op
    def tgi(self, day, control=None, method="delta", tolerance=1.0, baseline_day=None, seed=0):
        if method not in ("delta", "ratio"):
            raise SurvivalError("method is 'delta' (1 - ΔT/ΔC) or 'ratio' (1 - T/C)")
        L = self._vol()
        base = self._baseline(L, baseline_day)
        L = L[L["animal"].isin(base)]
        levels = self.groups(L)
        control = control or control_of(levels)
        if control is None or control not in levels:
            raise SurvivalError(f"name the control group (control=...); groups are {levels}")
        day = float(day)
        prov = {"tool": "tumour_tgi", "day": day, "control": control, "method": method}
        views = {}
        for view in ("available", "locf"):
            per = {}
            for g in levels:
                sub = L[L["group"] == g]
                vals = []
                for a, s in sub.groupby("animal"):
                    if view == "available":
                        d = (s["day"] - day).abs()
                        if d.min() <= tolerance + 1e-9:
                            vals.append((a, float(s.loc[d.idxmin(), "volume"]), base[a][1]))
                    else:
                        s2 = s[s["day"] <= day + tolerance + 1e-9]
                        if len(s2):
                            vals.append((a, float(s2["volume"].iloc[-1]), base[a][1]))
                per[g] = vals
            views[view] = per
        dropped = any(len(views["available"][g]) < len(views["locf"][g]) for g in levels)
        report_view = "locf" if dropped else "available"
        rng = np.random.default_rng(seed)
        out = {"day": day, "control": control, "method": method, "reported_view": report_view, "groups": [],
               "note": ("animals were removed before this day: the reported TGI carries their last volume forward "
                        "(locf); the available-animals value is stored too") if dropped else
               "every animal was measured on this day"}
        C = views[report_view][control]
        ps, treated = [], [g for g in levels if g != control]
        for g in levels:
            gid = clean_id_part(g)
            for view in ("available", "locf"):
                vals = views[view][g]
                self._num(f"tumour/tgi/day{_fmt_level(day)}/{gid}/mean_volume_{view}",
                          np.mean([v for _, v, _ in vals]) if vals else np.nan, "mm3",
                          f"mean volume on day {day:g} ({view}, {g})", prov)
                self._num(f"tumour/tgi/day{_fmt_level(day)}/{gid}/n_{view}", len(vals), "animals",
                          f"animals on day {day:g} ({view}, {g})", prov)
        for g in treated:
            gid = clean_id_part(g)
            row = {"group": g}
            for view in ("available", "locf"):
                T, Cv = views[view][g], views[view][control]
                val = _tgi(T, Cv, method)
                tc = 100 * np.mean([v for _, v, _ in T]) / np.mean([v for _, v, _ in Cv]) if T and Cv else float("nan")
                self._num(f"tumour/tgi/day{_fmt_level(day)}/{gid}/tgi_{view}", val, "%",
                          f"TGI on day {day:g} ({method}, {view}) {g} vs {control}", prov)
                self._num(f"tumour/tgi/day{_fmt_level(day)}/{gid}/t_over_c_{view}", tc, "%",
                          f"T/C on day {day:g} ({view}) {g} vs {control}", prov)
                row[view] = {"tgi_pct": _r(val, 2), "t_over_c_pct": _r(tc, 2), "n": len(T), "n_control": len(Cv)}
            T = views[report_view][g]
            val = _tgi(T, C, method)
            boots = []
            if len(T) >= 2 and len(C) >= 2:
                for _ in range(N_BOOT):
                    tb = [T[i] for i in rng.integers(0, len(T), len(T))]
                    cb = [C[i] for i in rng.integers(0, len(C), len(C))]
                    boots.append(_tgi(tb, cb, method))
            boots = np.array([b for b in boots if np.isfinite(b)])
            lo, hi = (np.percentile(boots, [2.5, 97.5]) if len(boots) > 100 else (np.nan, np.nan))
            p = float("nan")
            if len(T) >= 2 and len(C) >= 2:
                fl = self._floor(L)
                p = float(sps.ttest_ind(np.log(np.maximum([v for _, v, _ in T], fl)),
                                        np.log(np.maximum([v for _, v, _ in C], fl)), equal_var=False).pvalue)
            ps.append(p)
            base_id = f"tumour/tgi/day{_fmt_level(day)}/{gid}"
            self._num(f"{base_id}/tgi", val, "%", f"TGI on day {day:g} ({method}, {report_view}) {g} vs {control}", prov)
            self._num(f"{base_id}/tgi_ci_low", lo, "%", "TGI 95% bootstrap CI low", prov)
            self._num(f"{base_id}/tgi_ci_high", hi, "%", "TGI 95% bootstrap CI high", prov)
            self._num(f"{base_id}/p", p, "", f"Welch t-test on log volume, day {day:g} ({g} vs {control})", prov)
            row.update(tgi_pct=_r(val, 2), ci=[_r(lo, 2), _r(hi, 2)], p=_r(p, 6))
            out["groups"].append(row)
        adj = _holm(ps) if len(ps) > 1 else ps
        for g, pa in zip(treated, adj):
            self._num(f"tumour/tgi/day{_fmt_level(day)}/{clean_id_part(g)}/p_holm", pa, "",
                      f"Holm-adjusted p ({g} vs {control})", prov)
        for row, pa in zip(out["groups"], adj):
            row["p_holm"] = _r(pa, 6)
        self.store.text(f"tumour/tgi/day{_fmt_level(day)}/view", report_view, "the view the reported TGI uses", prov)
        out["artifact_prefix"] = f"tumour/tgi/day{_fmt_level(day)}/"
        self.results.setdefault("tgi", {})[day] = out
        return out

    # ------------------------------------------------------------ mixed model on log volume
    def _lmm_frame(self, L, levels, control):
        fl = self._floor(L)
        return pd.DataFrame({"logv": np.log(np.maximum(L["volume"].to_numpy(float), fl)),
                             "day": L["day"].to_numpy(float),
                             "group": pd.Categorical(L["group"], categories=[control] + [g for g in levels
                                                                                         if g != control]),
                             "animal": L["animal"].to_numpy()})

    @staticmethod
    def _fit_lmm(df, random="auto"):
        """log volume ~ group * day with a random intercept and slope per animal ('auto': a random intercept only when
        the slope model fails or does not converge). Returns (fit, used, rejected [(structure, why)])."""
        from .. import stats as stats_mod
        formula = "logv ~ group * day"
        tries = [("slope", "~day"), ("intercept", None)] if random == "auto" else \
            [("slope", "~day")] if random == "slope" else [("intercept", None)]
        fit, used, errs, rejected = None, None, [], []
        for nm, ref in tries:
            try:
                f = stats_mod.mixed_model(df, formula, "animal", ref)
            except stats_mod.StatsError as e:
                errs.append(str(e))
                rejected.append((nm, str(e)))
                continue
            if f["converged"] or nm == tries[-1][0]:
                fit, used = f, nm
                break
            rejected.append((nm, "; ".join(f["warnings"]) or "did not converge"))
        if fit is None:
            raise SurvivalError("; ".join(errs) or "the mixed model could not be fitted")
        return fit, used, rejected

    @_op
    def mixed_model(self, until_day=None, random="auto", control=None):
        L = self._vol(until_day)
        levels = self.groups(L)
        control = control or control_of(levels) or levels[0]
        df = self._lmm_frame(L, levels, control)
        if df["group"].nunique() < 2:
            raise SurvivalError("the mixed model compares groups: only one group has measurements")
        formula = "logv ~ group * day"
        fit, used, rejected = self._fit_lmm(df, random)
        self._resolved = {"random": used}
        self._drop("tumour.mixed_random_fallback")
        prov = {"tool": "tumour_mixed_model", "formula": formula, "random": fit["random"], "until_day": until_day,
                "control": control, "random_requested": random}
        terms = fit["terms"]
        out = {"formula": "log(volume) ~ group × day, random " + fit["random"] + " per animal", "control": control,
               "n_obs": fit["n_obs"], "animals": fit["n_groups"], "converged": fit["converged"],
               "random_structure": used, "random_requested": random, "groups": []}
        if fit.get("notes"):
            out["notes"] = fit["notes"]
        if rejected and used == "intercept":
            why = "; ".join(f"{nm}: {msg}" for nm, msg in rejected)[:300]
            out["random_fallback"] = why
            out["warning"] = ("the random slope per animal could not be fitted (" + why + "), so the model "
                                       "uses a random intercept only: it treats each animal's growth rate as the "
                                       "group's, and the group × day p-values are too small when animals grow at "
                                       "different rates")
            self._add(Finding("tumour.mixed_random_fallback", "warn",
                              "The mixed model fell back from a random intercept and slope per animal to a random "
                              "intercept only (" + why + "). Rate differences are kept, but their CIs and p-values "
                              "ignore animal-to-animal variation in growth rate and are too optimistic; report the "
                              "per-animal growth rates (tumour_growth) alongside.",
                              evidence={"rejected": [nm for nm, _ in rejected]}))
        slope = terms.get("day", {})
        self._num(f"tumour/mixed/{clean_id_part(control)}/log_growth_rate", slope.get("coef"), "per day",
                  f"log volume slope per day ({control})", prov)
        out["control_log_growth_rate"] = _r(slope.get("coef"), 5)
        for g in levels:
            if g == control:
                continue
            key = next((k for k in terms if k.startswith("group[T.") and k.endswith(":day") and f"[T.{g}]" in k), None)
            k0 = next((k for k in terms if k == f"group[T.{g}]"), None)
            if key is None:
                continue
            v = terms[key]
            gid = clean_id_part(g)
            for nm_, val, lab in (("rate_diff", v["coef"], "difference in log growth rate per day"),
                                  ("rate_diff_ci_low", v["ci_low"], "95% CI low"),
                                  ("rate_diff_ci_high", v["ci_high"], "95% CI high"), ("p", v["p"], "p (group × day)")):
                self._num(f"tumour/mixed/{gid}/{nm_}", val, "per day" if "rate" in nm_ else "",
                          f"{lab} ({g} vs {control})" + (f", t reference, {v['df']:.1f} df" if nm_ != "rate_diff"
                                                          and v.get("df") is not None else ""), prov)
            if v.get("p_z") is not None:   # the large-sample Wald z result, kept next to the t-reference one
                self._num(f"tumour/mixed/{gid}/p_z", v["p_z"], "", f"Wald z p (group × day, large-sample) ({g} vs "
                          f"{control})", prov)
            self._num(f"tumour/mixed/{gid}/log_growth_rate", (slope.get("coef") or 0) + v["coef"], "per day",
                      f"log volume slope per day ({g})", prov)
            row = {"group": g, "rate_diff": _r(v["coef"], 5), "ci": [_r(v["ci_low"], 5), _r(v["ci_high"], 5)],
                   "p": _r(v["p"], 6), "fold_per_week_vs_control": _r(math.exp(7 * v["coef"]), 3)}
            if v.get("p_z") is not None:
                row.update(df=v.get("df"), p_z=_r(v["p_z"], 6))
            if k0:
                row["day0_log_volume_diff"] = _r(terms[k0]["coef"], 4)
            out["groups"].append(row)
        if not fit["converged"]:
            out["warning"] = "; ".join(x for x in (out.get("warning"), "the model did not converge cleanly: "
                                                   + "; ".join(fit["warnings"])) if x)
        if fit.get("inference"):
            out["inference"] = fit["inference"]
            self.store.text("tumour/mixed/inference", fit["inference"], "how the mixed model's p-values and CIs are "
                            "computed", prov)
        self.store.text("tumour/mixed/random_structure", fit["random"], "random effects per animal used by the mixed "
                        "model" + (" (fallback from a random slope)" if out.get("random_fallback") else ""), prov)
        out["artifact_prefix"] = "tumour/mixed/"
        return out

    # ------------------------------------------------------------ in vivo drug combination: Bliss / HSA
    def _combinations(self, levels, control, combinations):
        """{combination group: (drug A group, drug B group)} from combinations (a list of combination group names,
        or {combination: [A, B]}) or, when none are given, every group whose name joins two other groups' names with
        +, _, &, /, 'and', 'plus' or 'with' (Her_Trast = Her + Trast)."""
        lower = {str(g).strip().lower(): g for g in levels if g != control}

        def split(name):
            parts = [p for p in COMBO_SPLIT.split(str(name).strip()) if p]
            if len(parts) == 2 and all(p.lower() in lower for p in parts):
                return lower[parts[0].lower()], lower[parts[1].lower()]
            return None
        out = {}
        if isinstance(combinations, dict):
            for c, ab in combinations.items():
                if c not in levels:
                    raise SurvivalError(f"no group {c!r}; groups are {levels}")
                ab = [x.strip() for x in COMBO_SPLIT.split(ab)] if isinstance(ab, str) else list(ab or [])
                bad = [x for x in ab if x not in levels]
                if len(ab) != 2 or bad:
                    raise SurvivalError(f"{c}: give the two single-agent groups, e.g. {{'{c}': ['A', 'B']}}; groups "
                                        f"are {levels}")
                out[c] = (ab[0], ab[1])
        elif combinations:
            for c in ([combinations] if isinstance(combinations, str) else combinations):
                if c not in levels:
                    raise SurvivalError(f"no group {c!r}; groups are {levels}")
                ab = split(c)
                if ab is None:
                    raise SurvivalError(f"cannot tell the single agents of {c!r} from its name: give "
                                        f"combinations={{'{c}': ['A', 'B']}} (groups {levels})")
                out[c] = ab
        else:
            out = {g: ab for g in levels if g != control and (ab := split(g))}
        if not out:
            raise SurvivalError("no combination group found (a group named like A_B or A + B where A and B are groups); "
                                f"give combinations={{'combination': ['A', 'B']}}; groups are {levels}")
        return out

    @_op
    def synergy(self, combinations=None, model="both", days=None, until_day=None, random="auto", control=None):
        """Drug-combination synergy on exponential tumour growth rates, as SynergyLMM (Romero-Becerra et al. 2025):
        for each combination AB of drugs A and B, a mixed model on log volume ~ group * day (random intercept and slope
        per animal) over the control, A, B and AB animals, refitted with the data up to each day. Expected growth rate
        of AB: Bliss independence beta_A + beta_B - beta_C (relative volumes multiply); highest single agent (HSA)
        min(beta_A, beta_B). The combination index CI(t) = exp((beta_AB - beta_expected) * t) is the observed / expected
        relative volume at day t (< 1 synergy, > 1 antagonism); its 95% CI and z-test p come from the fixed effects'
        covariance."""
        from scipy import stats as sps_

        from .. import stats as stats_mod
        models = ["bliss", "hsa"] if model in (None, "both") else [model]
        if any(m not in ("bliss", "hsa") for m in models):
            raise SurvivalError("model is bliss, hsa or both")
        L = self._vol(until_day)
        levels = self.groups(L)
        control = control or control_of(levels) or levels[0]
        combos = self._combinations(levels, control, combinations)
        prov = {"tool": "tumour_synergy", "model": models, "random_requested": random, "until_day": until_day,
                "control": control, "reference": "SynergyLMM (Romero-Becerra et al., Nat Commun 2025)"}
        rows, used_all, out = [], {}, {"control": control, "models": models, "combinations": []}
        for combo, (a, b) in combos.items():
            sub = L[L["group"].isin([control, a, b, combo])]
            t0 = float(sub["day"].min())
            all_days = sorted(float(d) for d in sub["day"].unique())
            if days:
                want = sorted(float(d) for d in days)
            else:   # every measurement day from the third on; at most SYNERGY_DAYS of them, the last always
                cand = all_days[2:]
                idx = np.unique(np.round(np.linspace(0, len(cand) - 1, min(len(cand), SYNERGY_DAYS))).astype(int))
                want = [cand[i] for i in idx] if cand else []
            res_c = {"combination": combo, "drug_a": a, "drug_b": b, "days": []}
            for d in want:
                part = sub[sub["day"] <= d + 1e-9]
                if part["day"].nunique() < 3 or part["group"].nunique() < 4:
                    continue
                df = self._lmm_frame(part, [control, a, b, combo], control)
                try:
                    fit, used, rejected = self._fit_lmm(df, random)
                except SurvivalError as e:
                    res_c["days"].append({"day": d, "error": str(e)[:200]})
                    continue
                used_all[f"{combo}/day{_fmt_level(d)}"] = used
                names = fit["cov_fe"]["names"]
                cov = np.asarray(fit["cov_fe"]["matrix"], float) if fit["cov_fe"]["matrix"] is not None else None
                beta = np.array([fit["terms"][n]["coef"] for n in names])

                def vec(g):
                    v = np.zeros(len(names))
                    v[names.index("day")] = 1.0
                    if g != control:
                        v[names.index(f"group[T.{g}]:day")] = 1.0
                    return v
                rate = {g: float(vec(g) @ beta) for g in (control, a, b, combo)}
                dt = d - t0
                row_d = {"day": d, "random": used, "rates": {g: _r(v, 5) for g, v in rate.items()}}
                for m in models:
                    if m == "bliss":
                        c = vec(combo) - vec(a) - vec(b) + vec(control)
                        expected = rate[a] + rate[b] - rate[control]
                    else:
                        best = a if rate[a] <= rate[b] else b
                        c = vec(combo) - vec(best)
                        expected = rate[best]
                    delta = float(c @ beta)
                    se = float(np.sqrt(max(c @ cov @ c, 0.0))) if cov is not None else float("nan")
                    z = delta / se if se > 0 else float("nan")
                    # t reference with the contrast's Satterthwaite df, else the combination's group x day df
                    # (stats.t_reference); z kept
                    tdf = stats_mod.contrast_df(fit, c) or \
                        (fit["terms"].get(f"group[T.{combo}]:day") or {}).get("df") or fit.get("df_between")
                    p_z = float(2 * sps_.norm.sf(abs(z))) if np.isfinite(z) else float("nan")
                    p = float(2 * sps_.t.sf(abs(z), tdf)) if np.isfinite(z) and tdf else p_z
                    q = float(sps_.t.ppf(0.975, tdf)) if tdf else 1.959964
                    ci = math.exp(delta * dt)
                    lo, hi = (math.exp((delta - q * se) * dt), math.exp((delta + q * se) * dt)) \
                        if np.isfinite(se) else (float("nan"), float("nan"))
                    call = ("synergy" if ci < 1 else "antagonism") if p < 0.05 else "no evidence against " + \
                        ("Bliss independence" if m == "bliss" else "the highest single agent")
                    base = f"tumour/synergy/{clean_id_part(combo)}/{m}/day{_fmt_level(d)}"
                    for k, v, unit, lab in (("combination_index", ci, "", "combination index (observed / expected "
                                             "relative volume)"), ("ci_low", lo, "", "95% CI low"),
                                            ("ci_high", hi, "", "95% CI high"),
                                            ("p", p, "", f"t-test p ({tdf} df)" if tdf else "z-test p"),
                                            ("p_z", p_z, "", "z-test p (large-sample)"),
                                            ("rate_diff", delta, "per day", "observed - expected log growth rate"),
                                            ("expected_rate", expected, "per day", "expected log growth rate")):
                        self._num(f"{base}/{k}", v, unit, f"{lab}, {m.upper()} {combo} = {a} + {b}, day {d:g}", prov)
                    row_d[m] = {"combination_index": _r(ci, 4), "ci": [_r(lo, 4), _r(hi, 4)], "p": _r(p, 6),
                                "rate_diff": _r(delta, 5), "rate_diff_se": _r(se, 5), "call": call}
                    rows.append({"combination": combo, "drug_a": a, "drug_b": b, "model": m, "day": d,
                                 "combination_index": ci, "ci_low": lo, "ci_high": hi, "p": p, "rate_diff": delta,
                                 "rate_diff_se": se, "observed_rate": rate[combo], "expected_rate": expected,
                                 "random": used, "call": call})
                res_c["days"].append(row_d)
            last = next((x for x in reversed(res_c["days"]) if "error" not in x), None)
            if last:
                res_c["last_day"] = {k: last[k] for k in ["day", "random"] + models}
            out["combinations"].append(res_c)
        if not rows:
            raise SurvivalError("no day had enough measurements (3 time points in the control, both single agents and "
                                "the combination) for the synergy model")
        self._resolved = {"random": used_all}
        self.store.table("tumour/synergy/table", pd.DataFrame(rows),
                         "drug-combination synergy (Bliss / HSA on mixed-model growth rates) per combination and day",
                         prov)
        self.results["synergy"] = True
        fall = sorted(k for k, v in used_all.items() if v == "intercept" and random == "auto")
        if fall:
            out["note"] = (f"{len(fall)} of {len(used_all)} fits fell back to a random intercept (too few time "
                           "points or animals for a random slope): " + ", ".join(fall[:6]))
        out["artifact_prefix"] = "tumour/synergy/"
        return out

    # ------------------------------------------------------------ time to a volume threshold
    @_op
    def threshold(self, threshold_mm3):
        L = self._vol()
        thr = float(threshold_mm3)
        rows = []
        for a, sub in L.groupby("animal"):
            hit = sub[sub["volume"] >= thr]
            if len(hit):
                rows.append({"animal": a, "group": sub["group"].iloc[0], "time": float(hit["day"].iloc[0]), "event": 1})
            else:
                rows.append({"animal": a, "group": sub["group"].iloc[0], "time": float(sub["day"].max()), "event": 0})
        name = f"threshold_{_fmt_level(thr)}"
        self.endpoints[name] = pd.DataFrame(rows)
        self.store.table(f"survival/{clean_id_part(name)}/animals", self.endpoints[name],
                         f"time to reach {thr:g} mm3 (event) or last measurement (censored)",
                         {"tool": "tumour_time_to_threshold", "threshold_mm3": thr})
        ep = self.endpoints[name]
        return {"endpoint": name, "threshold_mm3": thr, "events": int(ep["event"].sum()), "animals": int(len(ep)),
                "per_group": {g: {"reached": int(ep.loc[ep["group"] == g, "event"].sum()),
                                  "of": int((ep["group"] == g).sum())} for g in self.groups(ep)}}

    # ------------------------------------------------------------ review
    def review_payload(self):
        an = self.animals
        c = self.info.get("coding") or {}
        reasons = []
        if an["reason"].astype(str).str.strip().ne("").any():
            for r, sub in an.groupby("reason"):
                if not str(r).strip() or str(r).lower() == "nan":
                    continue
                reasons.append({"reason": r, "animals": int(len(sub)), "coded_event": int((sub["event"] == 1).sum()),
                                "coded_censored": int((sub["event"] == 0).sum()),
                                "suggested": classify_reason(r) or "unclear"})
        groups = []
        tend = float(an["time"].max()) if an["time"].notna().any() else float("nan")
        for g in self.groups():
            sub = an[an["group"] == g]
            row = {"group": g, "animals": int(len(sub)), "events": int((sub["event"] == 1).sum()),
                   "censored": int((sub["event"] == 0).sum()), "last_time": _r(sub["time"].max(), 2),
                   "events_at_last_time": int(((sub["event"] == 1) & (sub["time"] >= tend - max(1.0, 0.01 * tend)))
                                              .sum()) if np.isfinite(tend) else 0}
            if "survival" in self.endpoints:
                cv = ss.km(sub["time"].dropna(), sub.loc[sub["time"].notna(), "event"])
                med, lo, hi = ss.km_quantile(cv)
                row["median"] = _r(med, 2)
                xs, ys, _, _, _ = ss.step_points(cv, sub["time"].dropna(), sub.loc[sub["time"].notna(), "event"])
                row["curve"] = [[_r(x, 2), _r(y, 4)] for x, y in zip(xs, ys)]
            groups.append(row)
        flags = [f.to_dict() for f in self.findings if f.code in ("survival.censoring_backwards", "survival.event_coding",
                                                                  "tumour.dropout_bias", "survival.duplicate_id",
                                                                  "survival.measurement_after_death",
                                                                  "tumour.unequal_baseline", "tumour.weight_loss")]
        return {"kind": "survival", "title": "Survival: event coding and endpoints"
                + (f" ({self.current})" if self._tagged() else ""),
                **({"dataset": self.current, "datasets": list(self.datasets), "files": self._st()["files"]}
                   if self._tagged() else {}),
                "help": ("Check how events and censoring were read before anything is reported: which values (or "
                         "reasons for removal) count as an event, whether the coding is inverted, and the tumour volume "
                         "formula. Changes are applied by re-reading the data."),
                "coding": {"column": c.get("column"), "role": c.get("role"), "rule": c.get("rule"),
                           "event_values": c.get("event_values"), "censor_values": c.get("censor_values"),
                           "counts": c.get("counts"), "inverted": bool(self.info.get("invert_event"))},
                "reasons": reasons, "groups": groups,
                "volume_formula": self.info.get("formula"),
                "formulas": {k: v[0] for k, v in VOLUME_FORMULAS.items()},
                "weight_limit": self.info.get("weight_limit"),
                "has_volume": bool(self.long is not None and self.long["volume"].notna().any()),
                "flags": flags, "study_end": self.info.get("study_end")}

    def apply_review(self, response, paths):
        """Apply the scientist's coding and endpoint decisions: change the recorded load step and re-run every step.
        Returns (what changed, the new description)."""
        owners = self._owners()     # the current dataset's load step (a recipe from before datasets: the first)
        k = next((i for i, (o, w) in enumerate(zip(self.ops, owners)) if o["op"] == "load" and w == self.current),
                 None)
        if k is None and len(self.datasets) == 1:
            k = next((i for i, o in enumerate(self.ops) if o["op"] == "load"), None)
        if k is None:
            raise SurvivalError("nothing loaded")
        load = dict(self.ops[k])
        changes = {}
        if response.get("invert_event") is not None and bool(response["invert_event"]) != bool(load.get("invert_event")):
            changes["invert_event"] = bool(response["invert_event"])
        for key in ("event_values", "censor_values"):
            if response.get(key) is not None:
                changes[key] = [str(x) for x in response[key]]
        reasons = response.get("reasons") or {}
        if reasons:
            changes["event_reasons"] = sorted(r for r, v in reasons.items() if v == "event")
            changes["censor_reasons"] = sorted(r for r, v in reasons.items() if v == "censored")
        if response.get("volume_formula") and response["volume_formula"] != load.get("volume_formula", DEFAULT_FORMULA):
            if response["volume_formula"] not in VOLUME_FORMULAS:
                raise SurvivalError(f"volume_formula is one of {sorted(VOLUME_FORMULAS)}")
            changes["volume_formula"] = response["volume_formula"]
        if response.get("weight_loss_limit_pct") is not None:
            changes["weight_loss_limit_pct"] = float(response["weight_loss_limit_pct"])
        if not changes:
            return {}, self.describe()
        load.update(changes)
        self.ops[k] = load
        self.ops.append({"op": "review", "changes": changes} | ({"dataset": self.current} if self._tagged() else {}))
        self._rebuild(paths)
        return changes, self.describe()

    def _rebuild(self, paths, sheet=""):
        """Re-run every recorded step (all datasets) on the tables in paths; the current dataset stays current."""
        ops, keep = self.ops, self.current
        self._replaying = True
        try:
            self.datasets, self.current = {}, None
            _run_ops(self, ops, paths, sheet)
        finally:
            self._replaying = False
            self.current = keep if keep in self.datasets else next(iter(self.datasets), None)

    # ------------------------------------------------------------ tables
    def table(self, what, dataset=None):
        """A result table of one dataset, or of several (dataset='all' or a list) with a dataset column first; with
        named or several datasets the dataset column is always there."""
        names = self._targets(dataset)
        keep = self.current
        try:
            frames = []
            for n in names:
                self.current = n
                t = self._table(what)
                if self._tagged():
                    t = t.copy()
                    t.insert(0, "dataset", n)
                frames.append(t)
        finally:
            self.current = keep
        return frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)

    def _table(self, what):
        if what == "animals":
            self._need()
            return self.animals.drop(columns=["groups_seen"], errors="ignore")
        name = {"km": "curve", "risk": "risk"}.get(what)
        if name:
            ep = next(iter(self.results.get("km", {})), None)
            if ep is None:
                raise SurvivalError("call survival_km first")
            return _read_art(self.store, f"survival/{clean_id_part(ep)}/{name}")
        if what == "medians":
            rows = []
            for ep, info in self.results.get("km", {}).items():
                for g in info["levels"]:
                    b = f"survival/{clean_id_part(ep)}/{clean_id_part(g)}"
                    row = {"endpoint": ep, "group": g, **{k: _val(self.store, f"{b}/{k}") for k in
                                                          ("n", "events", "median", "median_ci_low",
                                                           "median_ci_high", "median_followup")}}
                    for t in info.get("times") or []:     # survival at the times survival_km was asked for
                        tid = f"t{_fmt_level(t)}"
                        row.update({f"surv_{tid}{k}": _val(self.store, f"{b}/surv/{tid}{k}")
                                    for k in ("", "_ci_low", "_ci_high")})
                    rows.append(row)
            if not rows:
                raise SurvivalError("call survival_km first")
            return pd.DataFrame(rows)
        if what == "hazard_ratios":
            frames = []
            for key, info in self.results.get("cox", {}).items():
                t = _read_art(self.store, info["base"] + "/table")
                t.insert(0, "model", key)
                frames.append(t)
            if not frames:
                raise SurvivalError("call survival_cox first")
            return pd.concat(frames, ignore_index=True)
        if what == "tests":
            return self._tests_table()
        if what == "rmst":
            frames = [_read_art(self.store, f"survival/{clean_id_part(ep)}/rmst/table")
                      for ep in self.results.get("rmst", {})]
            if not frames:
                raise SurvivalError("call survival_rmst first")
            return pd.concat(frames, ignore_index=True)
        if what in ("growth", "growth_available", "growth_locf"):
            t = _read_art(self.store, "tumour/growth/summary")
            return t if what == "growth" else t[t["view"] == what.split("_")[1]].reset_index(drop=True)
        if what == "growth_rates":
            return _read_art(self.store, "tumour/growth/rates")
        if what == "tgi":
            rows = []
            for day, res in self.results.get("tgi", {}).items():
                for r in res["groups"]:
                    rows.append({"day": day, "group": r["group"], "control": res["control"], "method": res["method"],
                                 "view": res["reported_view"], "tgi_pct": r.get("tgi_pct"),
                                 "ci_low": (r.get("ci") or [None, None])[0], "ci_high": (r.get("ci") or [None, None])[1],
                                 "p": r.get("p"), "p_holm": r.get("p_holm"),
                                 "tgi_available_pct": r["available"]["tgi_pct"], "tgi_locf_pct": r["locf"]["tgi_pct"],
                                 "t_over_c_pct": r[res["reported_view"]]["t_over_c_pct"]})
            if not rows:
                raise SurvivalError("call tumour_tgi first")
            return pd.DataFrame(rows)
        if what == "waterfall":
            return _read_art(self.store, "tumour/waterfall")
        if what == "synergy":
            if not self.results.get("synergy"):
                raise SurvivalError("call tumour_mixed_model with synergy first")
            return _read_art(self.store, "tumour/synergy/table")
        if what == "body_weight":
            return _read_art(self.store, "tumour/weight/summary")
        raise SurvivalError("what is animals, medians, km, risk, hazard_ratios, tests, rmst, growth, growth_available, "
                            "growth_locf, growth_rates, tgi, waterfall, body_weight or synergy")

    def _tests_table(self):
        """One row per endpoint and Cox term (one per endpoint without a Cox model): the log-rank test, the hazard
        ratio with its CI and Wald p, and the proportional-hazards test (the term's and the global p)."""
        rows, done = [], set()
        for key, info in self.results.get("cox", {}).items():
            ep, model = key.rsplit("/", 1)
            lr = f"survival/{clean_id_part(ep)}/logrank"
            t = _read_art(self.store, info["base"] + "/table")
            for _, r in t.iterrows():
                term = str(r["term"]).split("=", 1)[0]
                rows.append({"endpoint": ep, "model": model, "term": r["term"], "label": r["label"],
                             "logrank_p": _val(self.store, f"{lr}/p"), "hr": r["hr"], "hr_ci_low": r["lo"],
                             "hr_ci_high": r["hi"], "hr_p": r["p"],
                             "ph_p": _val(self.store, f"{info['base']}/zph/{clean_id_part(term)}/p"),
                             "ph_global_p": _val(self.store, f"{info['base']}/zph/global/p"),
                             "n": r.get("n"), "events": r.get("events")})
            done.add(ep)
        for ep in self.results.get("km", {}):
            if ep not in done and _val(self.store, f"survival/{clean_id_part(ep)}/logrank/p") is not None:
                rows.append({"endpoint": ep, "logrank_p": _val(self.store, f"survival/{clean_id_part(ep)}/logrank/p")})
        if not rows:
            raise SurvivalError("call survival_km (log-rank) or survival_cox first")
        return pd.DataFrame(rows)

    # ------------------------------------------------------------ verify / recipe
    def verify(self, ws=None) -> list[Finding]:
        if ws is not None and getattr(ws, "sheet_text", "") and self.datasets:
            keep = self.current
            self.current = next(iter(self.datasets))      # the sheet is checked once (arrive_check)
            try:
                self.arrive_check(ws.sheet_text)
            finally:
                self.current = keep
        return self.all_findings()

    def recipe(self):
        return {"version": 1, "ops": self.ops}


def _dataset_attr(name):
    return property(lambda self: self._st()[name], lambda self, value: self._st().__setitem__(name, value),
                    doc=f"the current dataset's {name}")


for _name in DATASET_STATE:
    setattr(SurvivalSession, _name, _dataset_attr(_name))


# ------------------------------------------------------------------ small helpers
def _fmt_level(x):
    try:
        f = float(x)
        return str(int(f)) if f.is_integer() else f"{f:g}".replace(".", "p")
    except (TypeError, ValueError):
        return str(x)


def _ref_text(name, levels):
    term = name.split("=", 1)[0]
    lv = levels.get(term) or []
    return lv[0] if lv else "reference"


def _msem(v, prefix):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    m = float(np.mean(v)) if len(v) else float("nan")
    sem = float(np.std(v, ddof=1) / math.sqrt(len(v))) if len(v) > 1 else float("nan")
    return {f"{prefix}_mean": m, f"{prefix}_sem": sem}


def _tgi(T, C, method):
    if not T or not C:
        return float("nan")
    t_d, c_d = np.mean([v for _, v, _ in T]), np.mean([v for _, v, _ in C])
    if method == "ratio":
        return float(100 * (1 - t_d / c_d)) if c_d else float("nan")
    t_0, c_0 = np.mean([b for _, _, b in T]), np.mean([b for _, _, b in C])
    dc = c_d - c_0
    return float(100 * (1 - (t_d - t_0) / dc)) if dc else float("nan")


def _holm(ps):
    ps = np.asarray(ps, float)
    out = np.full(len(ps), np.nan)
    ok = np.isfinite(ps)
    idx = np.argsort(np.where(ok, ps, np.inf))
    m = ok.sum()
    run = 0.0
    for rank, i in enumerate(idx[:m]):
        run = max(run, min(1.0, (m - rank) * ps[i]))
        out[i] = run
    return out.tolist()


def _read_art(store, aid):
    a = store.get(aid)
    if a is None or a.kind != "table":
        raise SurvivalError(f"{aid} has not been computed")
    return pd.read_csv(store.run_dir / a.path)


def _val(store, aid):
    a = store.get(aid)
    return None if a is None else a.value


# ------------------------------------------------------------------ replay
def _run_ops(sess, ops, paths, sheet=""):
    def find(name):
        n = str(name).replace("\\", "/")
        return next((p for p in paths if p.as_posix().endswith("/" + n) or p.name == n), None)
    for op in ops:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        if op["op"] == "review":
            continue
        if op["op"] == "load":
            want = list(kw.pop("files", None) or [])
            # a load made without file names (paths only) reads the tables it read then
            read = want or list((op.get("_resolved") or {}).get("tables") or {})
            use = [p for p in (find(n) for n in read) if p is not None] or list(paths)
            sess.load(**kw, files=want or None, _paths=use, _sheet=sheet,
                      _legacy=(op.get("_resolved") or {}).get("legacy"))
            continue
        if op["op"] == "mixed_model" and isinstance((op.get("_resolved") or {}).get("random"), str):
            kw["random"] = op["_resolved"]["random"]
        getattr(sess, op["op"])(**kw)


def replay(recipe, data, store: ArtifactStore, figures=False) -> SurvivalSession:
    """Re-run a recorded survival / tumour growth analysis on the tables (a list of paths or a folder)."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"]["survival"]
    paths = find_tables(data) if isinstance(data, (str, Path)) else [Path(p) for p in data]
    sess = SurvivalSession(store)
    sess.figures = figures
    sess._replaying = True
    try:
        _run_ops(sess, recipe["ops"], paths)
    finally:
        sess._replaying = False
    sess.ops = list(recipe["ops"])
    return sess


# ------------------------------------------------------------------ methods
REFERENCES = {
    "kaplan_meier": "Kaplan EL, Meier P. Nonparametric estimation from incomplete observations. J Am Stat Assoc. "
                    "1958;53:457-481.",
    "greenwood": "Greenwood M. The natural duration of cancer. Reports on Public Health and Medical Subjects. "
                 "1926;33:1-26.",
    "logrank": "Mantel N. Evaluation of survival data and two new rank order statistics arising in its consideration. "
               "Cancer Chemother Rep. 1966;50:163-170.",
    "cox": "Cox DR. Regression models and life-tables. J R Stat Soc B. 1972;34:187-220.",
    "efron": "Efron B. The efficiency of Cox's likelihood function for censored data. J Am Stat Assoc. "
             "1977;72:557-565.",
    "zph": "Grambsch PM, Therneau TM. Proportional hazards tests and diagnostics based on weighted residuals. "
           "Biometrika. 1994;81:515-526.",
    "therneau": "Therneau TM, Grambsch PM. Modeling Survival Data: Extending the Cox Model. Springer; 2000.",
    "statsmodels": "Seabold S, Perktold J. statsmodels: econometric and statistical modeling with Python. Proc 9th "
                   "Python in Science Conf. 2010.",
    "arrive": "Percie du Sert N, Hurst V, Ahluwalia A, et al. The ARRIVE guidelines 2.0: updated guidelines for "
              "reporting animal research. PLoS Biol. 2020;18:e3000410.",
    "rmst": "Royston P, Parmar MKB. Restricted mean survival time: an alternative to the hazard ratio for the design "
            "and analysis of randomized trials with a time-to-event outcome. BMC Med Res Methodol. 2013;13:152.",
    "schemper": "Schemper M, Smith TL. A note on quantifying follow-up in studies of failure time. Control Clin "
                "Trials. 1996;17:343-346.",
    "synergylmm": "Romero-Becerra R, Zhao Z, Nebdal D, et al. Improved analysis of in vivo drug combination "
                  "experiments with a comprehensive statistical framework and web-tool. Nat Commun. 2025;16:10151.",
}


def methods_text(recipe):
    """The survival / tumour growth methods paragraph, every parameter taken from the recipe. Returns (text, refs)."""
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"].get("survival") or {"ops": []}
    ops = recipe.get("ops", [])
    s, refs = [], []
    loads = [o for o in ops if o["op"] == "load"]
    load = loads[0] if loads else None
    several = len(loads) > 1 or any(o.get("dataset") for o in loads)
    for o in loads:
        res = o.get("_resolved") or {}
        c = res.get("coding") or {}
        files = ", ".join(o.get("files") or list((res.get("tables") or {}).keys())) or "the data tables"
        subj = res.get("subjects") or "animals"
        name = o.get("dataset") or res.get("dataset") or files
        noun = 'Patient' if subj == 'patients' else 'Animal' if subj == 'animals' else 'Subject'
        if several and o is load:
            s.append(f"{len(loads)} datasets were analysed separately, each with its own curves, tests and models: "
                     + "; ".join(f"{x.get('dataset') or (x.get('_resolved') or {}).get('dataset') or 'data'} ("
                                 + ", ".join(x.get("files") or list((x.get("_resolved") or {}).get("tables") or {}))
                                 + ")" for x in loads) + ".")
        lead = f"In {name}, e" if several else "E"
        s.append(f"{noun} data ({'each dataset' if several else files}) were analysed in BioAnalyst"
                 + (f"; times are in {res['time_unit']}" if res.get("time_unit") and res["time_unit"] != "days" else "")
                 + ".")
        if c:
            ev = ", ".join(map(str, c.get("event_values") or [])) or "none"
            ce = ", ".join(map(str, c.get("censor_values") or [])) or "none"
            txt = (f"vents were read from the {c.get('column') or c.get('role')} column ({c.get('rule')}; event: "
                   f"{ev}; censored: {ce})" + (", with the file's coding inverted (1 = censored in the file)" if
                                               c.get("inverted") else "") + f"; {subj} without an event were "
                   "censored at their last observation.")
            # the same coding in every dataset is said once
            def rule(x):
                return {k: v for k, v in ((x.get("_resolved") or {}).get("coding") or {}).items() if k != "counts"}
            s.append("E" + txt if several and all(rule(x) == rule(o) for x in loads) else lead + txt)
        if o.get("event_reasons") or o.get("censor_reasons"):
            s.append(("" if not several else f"{name}: ") + "Reasons for removal counted as events: "
                     + (", ".join(o.get("event_reasons") or []) or "none")
                     + "; as censoring: " + (", ".join(o.get("censor_reasons") or []) or "none") + ".")
    if load:
        f = load.get("volume_formula", DEFAULT_FORMULA)
        if any(o["op"] in ("growth", "tgi", "mixed_model", "threshold") for o in ops):
            s.append(f"Tumour volume was calculated from caliper length L (the longer diameter) and width W as "
                     f"{VOLUME_FORMULAS.get(f, (f,))[0]}.")
    if any(o["op"] == "review" for o in ops):
        ch = [o["changes"] for o in ops if o["op"] == "review"]
        s.append("The event coding and endpoint definitions were confirmed by the investigator before analysis"
                 + (f" (changed: {', '.join(sorted({k for c in ch for k in c}))})" if any(ch) else "") + ".")
    kms = [o for o in ops if o["op"] == "km"]
    if kms:
        refs += ["kaplan_meier", "greenwood"]
        eps = sorted({o.get("endpoint", "survival") for o in kms})
        s.append(f"Survival curves ({', '.join(eps)}) were estimated by the Kaplan-Meier method with Greenwood standard "
                 "errors and 95% confidence intervals on the log scale; median times with 95% CIs are where the curve "
                 "and its confidence limits cross 0.5, and numbers at risk are shown under the curves (as R's survival "
                 "package computes them). Median follow-up was estimated by the reverse Kaplan-Meier method.")
        refs.append("schemper")
        st = sorted({o["strata"] for o in kms if o.get("strata")})
        s.append("Groups were compared with the log-rank test" + (f", stratified by {', '.join(st)}" if st else "")
                 + "; with more than two groups, pairwise log-rank p-values were adjusted by Holm's method.")
        refs.append("logrank")
    for o in [o for o in ops if o["op"] == "rmst"]:
        tau = o.get("tau")
        s.append(f"Restricted mean survival time ({o.get('endpoint', 'survival')}) up to "
                 + (f"{float(tau):g}" if tau not in (None, "", "auto") else "the shortest of the groups' longest "
                    "follow-up times") + " was estimated as the area under each group's Kaplan-Meier curve with a "
                 "Greenwood-type standard error; groups were compared with the reference by the difference and the "
                 "ratio of RMST with 95% CIs and z-tests (Holm-adjusted across contrasts), as R's survRM2.")
        refs += ["kaplan_meier", "rmst"]
    coxes = [o for o in ops if o["op"] == "cox"]
    if coxes:
        refs += ["cox", "efron", "zph"]
        for o in coxes:
            s.append(f"Hazard ratios were estimated by Cox proportional-hazards regression ({o.get('endpoint', 'survival')}"
                     f"; covariates: {', '.join(o.get('covariates') or ['group'])}"
                     + (f"; stratified by {o['strata']}" if o.get("strata") else "") + "; Efron's method for ties) "
                     "with Wald 95% CIs. Proportional hazards were tested with score tests on scaled Schoenfeld "
                     f"residuals against {'Kaplan-Meier-transformed' if o.get('ph_transform', 'km') == 'km' else o.get('ph_transform')} "
                     "time (Grambsch and Therneau; R's cox.zph).")
    gr = [o for o in ops if o["op"] == "growth"]
    if gr:
        o = gr[-1]
        s.append("Tumour growth was summarised per group and day as mean ± SEM of the volume and of the volume relative "
                 "to each animal's baseline" + (f" (day {o['baseline_day']:g})" if o.get("baseline_day") is not None
                                                else " (its first measurement)")
                 + "; because animals removed at humane endpoints leave the late means to the remaining animals, both "
                   "the mean of the animals measured each day and the mean with each removed animal's last volume "
                   "carried forward are reported. Per-animal growth rates are the slopes of log volume against time "
                   "(least squares; volumes of 0 set to half the smallest measured volume), and starting volumes were "
                   "compared between groups as a randomisation check. Best response is the lowest % change from "
                   "baseline after the first measurement.")
    for o in [o for o in ops if o["op"] == "tgi"]:
        meth = ("1 − (mean T_d − mean T_0)/(mean C_d − mean C_0)" if o.get("method", "delta") == "delta"
                else "1 − mean T_d / mean C_d")
        s.append(f"Tumour growth inhibition on day {float(o['day']):g} was TGI = 100 × [{meth}] against "
                 f"{o.get('control') or 'the control group'}, with a 95% bootstrap CI ({N_BOOT} resamples of animals "
                 "within groups) and Welch's t-test on log volume (Holm-adjusted across groups).")
    for o in [o for o in ops if o["op"] == "mixed_model"]:
        rnd = (o.get("_resolved") or {}).get("random") or o.get("random", "auto")
        s.append("Log tumour volume was modelled by a linear mixed model with group, day and their interaction as "
                 f"fixed effects and a random {'intercept and slope' if rnd == 'slope' else 'intercept'} per animal "
                 "(REML; statsmodels MixedLM); the group × day terms are differences in log growth rate from the "
                 "control." + (f" Data up to day {float(o['until_day']):g} were used." if o.get("until_day") else ""))
        refs.append("statsmodels")
    for o in [o for o in ops if o["op"] == "synergy"]:
        m = o.get("model") or "both"
        s.append("Drug-combination effects were tested on exponential growth rates as in SynergyLMM: for each "
                 "combination, the same mixed model (random intercept and slope per animal, a random intercept where "
                 "the slope could not be fitted) was fitted to the control, single-agent and combination animals with "
                 "the data up to each day; the expected combination growth rate was "
                 + {"bliss": "β_A + β_B − β_control (Bliss independence)", "hsa": "the lower single-agent rate (highest "
                    "single agent)"}.get(m, "β_A + β_B − β_control (Bliss independence) or the lower single-agent rate "
                                            "(highest single agent)")
                 + ", and the combination index exp((β_AB − β_expected)·t) was tested with a Wald z-test from the "
                   "fixed effects' covariance.")
        refs += ["synergylmm", "statsmodels"]
    for o in [o for o in ops if o["op"] == "threshold"]:
        s.append(f"Time to reach {float(o['threshold_mm3']):g} mm³ was the first measurement day at or above it (event); "
                 "animals that never reached it were censored at their last measurement.")
    if load and (load.get("_resolved") or {}).get("tables"):
        lim = load.get("weight_loss_limit_pct", WEIGHT_LOSS_LIMIT)
        if any("weight" in (t.get("columns") or {}) for t in load["_resolved"]["tables"].values()):
            s.append(f"Body weight was expressed as % change from each animal's first weight; losses of more than "
                     f"{float(lim):g}% were flagged.")
    if kms or coxes or gr or any(o["op"] == "rmst" for o in ops):
        refs += ["statsmodels", "arrive"]
    return " ".join(dict.fromkeys(s)), list(dict.fromkeys(refs))
