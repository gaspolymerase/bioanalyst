"""Agent tools for survival and in vivo tumour growth (registered with the shared @tool registry).

The session lives in ws.assays["survival"]; every number a tool returns is stored as an artifact (survival/<endpoint>/...,
tumour/...) that the report cites. Findings of the session (survival.*, tumour.*) are kept in step with the workspace's
finding log after each call: a re-load that no longer raises one (e.g. after inverting a backwards coding) removes it.
"""

import json

import pandas as pd

from . import tools as T
from .assays.survival import SurvivalSession, VOLUME_FORMULAS, find_tables, table_hint
from .tools import INTERACTIVE_TOOLS, ToolError, tool

PREFIXES = ("survival.", "tumour.")
# every survival / tumour step takes the dataset it runs on (survival_load dataset=...)
DATASET_PARAM = {"description": "the dataset to run on when several are loaded (survival_load dataset=...): a name, a "
                                "list of names, or 'all' for each one; default the only dataset"}


def _sess(ws) -> SurvivalSession:
    s = ws.assays.get("survival")
    if s is None:
        raise ToolError("call survival_load first")
    return s


def _sync(ws, s, before=None):
    """Make the workspace's survival/tumour findings those of the session; return the new or changed ones."""
    found = s.all_findings()
    current = {ws.findings.key(f): f for f in found}
    for f in [f for f in ws.findings.items if f.code.startswith(PREFIXES) and ws.findings.key(f) not in current]:
        ws.findings.items.remove(f)
        if not str(ws.findings.acknowledged.get(ws.findings.key(f), "")).startswith("resolved:"):
            ws.findings.acknowledged.pop(ws.findings.key(f), None)
    before = before if before is not None else set()
    ws.findings.extend(found)
    return [f for f in found if (f.code, tuple(f.samples), f.message) not in before]


def _run(ws, fn, **kw):
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.all_findings()}
    res = fn(**kw)
    new = _sync(ws, s, before)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


def _paths(ws, files):
    if files:
        return [ws.data_path(f) for f in files]
    from .tabular import rows
    out = []
    for p in find_tables(ws.data_dir):
        try:
            head = next((r for r in rows(p, limit=6) if any(r)), [])
        except Exception:  # noqa: BLE001 - an unreadable table is not one of ours
            continue
        if table_hint(head):
            out.append(p)
    if not out:
        raise ToolError("no table with animals and days (tumour measurements) or times and events (survival) in the "
                        f"data folder; tables: {[p.name for p in find_tables(ws.data_dir)]}. Name them with files=[...] "
                        "and columns={role: column}")
    return out


@tool("Load in vivo / survival tables (CSV or Excel; all recognised tables if none are named): measurements with one row "
      "per animal and day (animal, group, day or date, tumour length and width in mm or a volume, body weight, "
      "optionally status and reason) and/or a survival table with one row per animal or patient (time, event or "
      "censoring, group, reason, other covariates). Columns are found by name (time also as efs/pfs/os/dfs/rfs, "
      "*_months, *_days ...; the unit comes from the name or the sheet, see time_unit); the control arm is found "
      "by name (control, vehicle, placebo, standard of care, SOC, chemotherapy ...). Give columns={role: column} for "
      "unusual names (roles: animal, group, day, date, time, event, censor, reason, length, width, volume, weight, "
      "death_day, start_date). "
      "Event coding: 0/1 (1 = event), 1/2 (2 = event, R), words, a censoring column (1 = censored) or the reason alone; "
      "the result's event_coding says what was used: event_values / censor_values set it, invert_event flips it, "
      "event_reasons / censor_reasons decide reasons. Volume = L x W^2 / 2 by default (volume_formula). Checks: "
      "duplicate animal ids, measurements after a recorded death, weight loss beyond the limit, censoring that looks "
      "coded backwards, too few animals per group, ARRIVE items missing from the sheet.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "columns": {"type": "object", "additionalProperties": {"type": "string"},
                   "description": "{role: column name}, e.g. {\"animal\": \"Mouse #\", \"event\": \"Dead?\"}"},
       "event_values": {"type": "array", "items": {"type": "string"}, "description": "values that mean an event"},
       "censor_values": {"type": "array", "items": {"type": "string"}, "description": "values that mean censored"},
       "invert_event": {"type": "boolean", "description": "the file codes 1 = censored: flip the event indicator"},
       "event_reasons": {"type": "array", "items": {"type": "string"},
                         "description": "reasons for removal that count as an event (e.g. humane endpoint)"},
       "censor_reasons": {"type": "array", "items": {"type": "string"},
                          "description": "reasons that are censoring (e.g. end of study, accidental death)"},
       "volume_formula": {"type": "string", "enum": list(VOLUME_FORMULAS)},
       "day_zero": {"type": "string", "description": "date of day 0 (implantation/randomisation) when days come from "
                                                     "dates; default the first date"},
       "weight_loss_limit_pct": {"type": "number", "description": "flag body-weight loss beyond this % (default 20)"},
       "time_unit": {"type": "string", "enum": ["auto", "days", "weeks", "months", "years"],
                     "description": "unit of survival times; auto: from the column name (efs_months), the sheet, "
                                    "else days"},
       "subjects": {"type": "string", "enum": ["auto", "animals", "patients", "subjects"],
                    "description": "noun for counts; auto: patients for a patient id column or times in months/years"},
       "dataset": {"type": "string",
                   "description": "name of this dataset (population, cohort, experiment), e.g. 'cps10'. Several "
                                  "datasets live side by side: load each file (or set of files) as its own dataset and "
                                  "pass dataset= to the other steps. Default: the files loaded before replace their "
                                  "dataset; other files become a new dataset named after the first file"},
       "reset": {"type": "boolean", "description": "discard every dataset loaded before (start over)"}})
def survival_load(ws, files=None, columns=None, event_values=None, censor_values=None, invert_event=False,
                  event_reasons=None, censor_reasons=None, volume_formula="lw2_half", day_zero=None,
                  weight_loss_limit_pct=None, time_unit=None, subjects=None, dataset=None, reset=False):
    paths = _paths(ws, files)
    s = ws.assays.get("survival")
    if s is None or reset:
        s = SurvivalSession(ws.store)
        ws.assays["survival"] = s
    kw = {"files": [str(p.relative_to(ws.data_dir)) for p in paths], "columns": columns, "dataset": dataset or None,
          "event_values": event_values, "censor_values": censor_values, "invert_event": bool(invert_event),
          "event_reasons": event_reasons, "censor_reasons": censor_reasons, "volume_formula": volume_formula,
          "day_zero": day_zero, "time_unit": time_unit if time_unit not in ("", "auto") else None,
          "subjects": subjects if subjects not in ("", "auto") else None}
    if weight_loss_limit_pct is not None:
        kw["weight_loss_limit_pct"] = float(weight_loss_limit_pct)
    res = _run(ws, s.load, **{k: v for k, v in kw.items() if v is not None}, _paths=paths, _sheet=ws.sheet_text)
    # the groups the data state are the conditions (animals are the replicates), unless the sheet's were recorded
    if not ws.conditions and s.animals is not None:
        an = s.animals.drop_duplicates("animal")
        ws.conditions = {str(a): {"group": str(g), "subject": str(a)} for a, g in zip(an["animal"], an["group"])}
        ws.store.table("study/conditions", pd.DataFrame([{"sample": k, **v} for k, v in ws.conditions.items()]),
                       "sample conditions (groups from the data table)")
        res["conditions"] = (f"recorded {len(ws.conditions)} animals with their group from the table (group field "
                             "'group'); compare_groups can use them")
    res["next"] = ("check event_coding, then survival_km / survival_cox for survival and tumour_growth / tumour_tgi for "
                   "tumour volumes" + (f"; {len(s.datasets)} datasets are loaded ({', '.join(s.datasets)}): pass "
                                       "dataset=<name> (or dataset='all') to every survival and tumour step"
                                       if len(s.datasets) > 1 else "")
                   + ("; a scientist is following: call review_survival first"
                      if getattr(ws, "interactive", False) and ws.review_handler else ""))
    return res


@tool("Kaplan-Meier survival per group (or group_by another column, or a list of columns): survival curves with "
      "Greenwood 95% CIs (log scale), median survival with its 95% CI (as R's survfit), numbers at risk, median "
      "follow-up (reverse KM), survival at chosen times, and the log-rank test across groups (stratified by strata=; "
      "pairwise with Holm's adjustment for more than two groups). endpoint 'survival' (time to event from the data) or "
      "one tumour_time_to_threshold made. Findings: too few events per group, follow-up that differs between groups. "
      "Stored as survival/<endpoint>/<group>/median (median_ci_low/high, n, events), survival/<endpoint>/logrank/p "
      "(a named dataset: survival/<dataset>/<endpoint>/...).",
      {"endpoint": {"type": "string"},
       "group_by": {"description": "'group' (default), another column, a list of columns, or 'all'"},
       "times": {"type": "array", "items": {"type": "number"}, "description": "times for survival estimates"},
       "strata": {"type": "string", "description": "column to stratify the log-rank test by (e.g. cohort, sex)"},
       "dataset": DATASET_PARAM})
def survival_km(ws, endpoint="survival", group_by="group", times=None, strata=None, dataset=None):
    s = _sess(ws)
    return _run(ws, s.km, endpoint=endpoint, group_by=group_by, times=times, strata=strata, dataset=dataset)


@tool("Cox proportional-hazards model: hazard ratios with 95% CIs and Wald p for each covariate (default ['group'], "
      "against the control group; reference={column: level} or a group name), likelihood-ratio/Wald/score tests, "
      "concordance, Efron ties, optionally stratified (strata=column). Then the proportional-hazards test of R's "
      "cox.zph: a score test per term and global on Schoenfeld residuals against KM-transformed time (ph_transform "
      "km/identity/log/rank). Findings: proportional hazards violated, too few events per coefficient; a group with no "
      "events is reported as not estimable. Stored as survival/<endpoint>/cox/<model>/<term>/hr (hr_ci_low, hr_ci_high, "
      "p) and .../zph/<term>/p, .../zph/global/p.",
      {"endpoint": {"type": "string"},
       "covariates": {"type": "array", "items": {"type": "string"}, "description": "columns, e.g. [\"group\", \"sex\"]"},
       "reference": {"description": "the control level: a group name, or {column: level}"},
       "strata": {"type": "string"},
       "categorical": {"type": "array", "items": {"type": "string"},
                       "description": "numeric columns to treat as categories"},
       "ph_transform": {"type": "string", "enum": ["km", "identity", "log", "rank"]},
       "name": {"type": "string", "description": "model name for the artifact IDs (default: the covariates)"},
       "dataset": DATASET_PARAM})
def survival_cox(ws, endpoint="survival", covariates=None, reference=None, strata=None, categorical=None,
                 ph_transform="km", name=None, dataset=None):
    s = _sess(ws)
    if isinstance(reference, str) and reference.strip().startswith("{"):
        reference = json.loads(reference)
    return _run(ws, s.cox, endpoint=endpoint, covariates=covariates, reference=reference, strata=strata,
                categorical=categorical, ph_transform=ph_transform, name=name, dataset=dataset)


@tool("Restricted mean survival time (RMST) up to a horizon tau: per group the area under the Kaplan-Meier curve "
      "(mean time free of the event over 0..tau) with a Greenwood-type SE and 95% CI, and each group against the "
      "reference (control by default): RMST difference and ratio with 95% CIs and z-test p (Holm-adjusted across "
      "contrasts when there are more than two groups), as R's survRM2. It does not need proportional hazards: use it "
      "when survival_cox finds them violated or the curves cross. tau defaults to the smallest of the groups' largest "
      "follow-up times; a tau past a group's follow-up is refused. Choose tau before seeing the results. Stored as "
      "survival/<endpoint>/rmst/<group>/rmst (se, ci_low, ci_high), survival/<endpoint>/rmst/<group>_vs_<reference>/"
      "diff (diff_ci_low, diff_ci_high, p, ratio, ratio_ci_low, ratio_ci_high, p_holm), survival/<endpoint>/rmst/tau "
      "(a named dataset: survival/<dataset>/<endpoint>/...).",
      {"endpoint": {"type": "string"},
       "tau": {"type": "number", "description": "time horizon, in the time unit of the data (default: the smallest of "
                                                 "the groups' largest follow-up times)"},
       "group_by": {"description": "'group' (default) or another column"},
       "reference": {"type": "string", "description": "the reference group (default: the control group)"},
       "dataset": DATASET_PARAM})
def survival_rmst(ws, endpoint="survival", tau=None, group_by="group", reference=None, dataset=None):
    s = _sess(ws)
    return _run(ws, s.rmst, endpoint=endpoint, tau=tau, group_by=group_by, reference=reference, dataset=dataset)


@tool("Tumour growth from the measurements: volume per animal and day (formula from survival_load), volume relative to "
      "each animal's baseline (first measurement or baseline_day), group mean +- SEM per day in two views: 'available' "
      "(animals still measured, with n) and 'locf' (each removed animal's last volume carried forward); the randomisation "
      "check (starting volumes per group, test on log volume); per-animal log-linear growth rates and doubling times; "
      "best response (lowest % change from baseline after best_from_day) for a waterfall; body-weight change. "
      "Findings: animals removed early (humane endpoints) that bias the late means of the survivors, unequal starting "
      "volumes. Stored as tumour/group/<group>/... (n_animals: animals per group; growth_rate_mean), "
      "tumour/animal/<animal>/growth_rate, tumour/baseline/..., tables tumour/growth/summary (n, n_animals per group "
      "and day) and tumour/waterfall.",
      {"baseline_day": {"type": "number"}, "until_day": {"type": "number"}, "best_from_day": {"type": "number"},
       "dataset": DATASET_PARAM})
def tumour_growth(ws, baseline_day=None, until_day=None, best_from_day=None, dataset=None):
    s = _sess(ws)
    return _run(ws, s.growth, baseline_day=baseline_day, until_day=until_day, best_from_day=best_from_day,
                dataset=dataset)


@tool("Tumour growth inhibition on a stated day against the control group: method 'delta' (TGI = 100 x (1 - (mean T_d - "
      "mean T_0) / (mean C_d - mean C_0)), default) or 'ratio' (100 x (1 - T/C)); T/C %, a 95% bootstrap CI (animals "
      "resampled within groups) and Welch's t-test on log volume (Holm-adjusted over groups). Animals measured within "
      "tolerance days of the day count; both views are stored, and when animals were removed before the day the "
      "reported TGI carries their last volume forward (locf). Stored as tumour/tgi/day<d>/<group>/tgi (tgi_ci_low, "
      "tgi_ci_high, p, tgi_available, tgi_locf, t_over_c_...).",
      {"day": {"type": "number"}, "control": {"type": "string"},
       "method": {"type": "string", "enum": ["delta", "ratio"]}, "tolerance": {"type": "number"},
       "dataset": DATASET_PARAM}, ["day"])
def tumour_tgi(ws, day, control=None, method="delta", tolerance=1.0, dataset=None):
    s = _sess(ws)
    return _run(ws, s.tgi, day=day, control=control, method=method, tolerance=tolerance, dataset=dataset)


@tool("Linear mixed model on log tumour volume: group, day and group x day as fixed effects, random intercept and "
      "slope per animal ('auto' falls back to a random intercept, with a finding, only when the slope model fails). "
      "Uses every measurement, so animals removed early still contribute their growth. The group x day terms are the "
      "differences in log growth rate per day from the control (with 95% CI and p); random_structure says which model "
      "was used. synergy='bliss'|'hsa'|'both' adds drug-combination synergy as SynergyLMM: per combination (groups "
      "named A_B / A + B, or combinations={combo: [A, B]}) the model is refitted on control, A, B, AB up to each day; "
      "combination index = observed / expected relative volume (Bliss: rate_A + rate_B - rate_control; HSA: the better "
      "single agent), < 1 synergy, with 95% CI and p. Stored as tumour/mixed/<group>/rate_diff (rate_diff_ci_low/high, "
      "p), tumour/mixed/<group>/log_growth_rate, tumour/synergy/<combo>/<model>/day<d>/combination_index (ci_low, "
      "ci_high, p); table synergy.",
      {"until_day": {"type": "number"}, "random": {"type": "string", "enum": ["auto", "slope", "intercept"]},
       "control": {"type": "string"},
       "synergy": {"type": "string", "enum": ["none", "bliss", "hsa", "both"],
                   "description": "also test drug combinations (default none)"},
       "combinations": {"description": "combination groups: a list of names (A_B, A + B) or {combo: [A, B]}; default "
                                       "every group named after two other groups"},
       "synergy_days": {"type": "array", "items": {"type": "number"},
                        "description": "days to evaluate synergy at (default up to 10 measurement days, the last "
                                       "included)"},
       "dataset": DATASET_PARAM})
def tumour_mixed_model(ws, until_day=None, random="auto", control=None, synergy=None, combinations=None,
                       synergy_days=None, dataset=None):
    s = _sess(ws)
    res = _run(ws, s.mixed_model, until_day=until_day, random=random, control=control, dataset=dataset)
    if synergy and synergy != "none":
        if isinstance(combinations, str) and combinations.strip().startswith(("{", "[")):
            combinations = json.loads(combinations)
        res["synergy"] = _run(ws, s.synergy, combinations=combinations, model=synergy, days=synergy_days,
                              until_day=until_day, random=random, control=control, dataset=dataset)
    return res


@tool("Time for each tumour to reach a volume (mm^3) as a survival endpoint: the first measurement at or above it is the "
      "event, animals that never reach it are censored at their last measurement. Then Kaplan-Meier and the log-rank "
      "test on it, as survival_km (endpoint threshold_<volume>).",
      {"threshold_mm3": {"type": "number"}, "group_by": {"description": "default 'group'"},
       "dataset": DATASET_PARAM}, ["threshold_mm3"])
def tumour_time_to_threshold(ws, threshold_mm3, group_by="group", dataset=None):
    s = _sess(ws)
    names = s._targets(dataset)
    if len(names) > 1 or dataset == "all" or isinstance(dataset, list):
        return {"datasets": {n: tumour_time_to_threshold(ws, threshold_mm3, group_by, n) for n in names}}
    res = _run(ws, s.threshold, threshold_mm3=threshold_mm3, dataset=names[0])
    res["kaplan_meier"] = _run(ws, s.km, endpoint=res["endpoint"], group_by=group_by, dataset=names[0])
    return res


@tool("Write a survival / tumour table to a CSV: what = animals (one row per animal: group, time, event, reason), "
      "medians (per endpoint and group, with CI and n, and surv_t<T> with its CI for the times given to survival_km), "
      "km (curve points), risk (numbers at risk), hazard_ratios, tests (per endpoint and Cox term: logrank_p, hr, "
      "hr_ci_low, hr_ci_high, hr_p, ph_p, ph_global_p), rmst (per endpoint and group: tau, rmst, se, ci_low, ci_high, "
      "and against the reference diff, diff_ci_low, diff_ci_high, p, ratio, ratio_ci_low, ratio_ci_high), growth (both views), growth_available, growth_locf, "
      "growth_rates (per animal), tgi, waterfall, body_weight, synergy. With several datasets, dataset='all' writes "
      "every dataset's rows with a dataset column first. "
      "columns picks, renames and reshapes (case-insensitive): a list of fields, {\"out\": \"field\"}, "
      "\"field|first\" / |last / |count / |round:N, {\"col\": \"const:X\"}; rescale with |mul:X / |div:X (a "
      "fraction as percent: {\"pct_36\": \"surv_t36|mul:100\"}) and relabel values with |map:a=b;c=d (e.g. "
      "{\"arm\": \"group|map:veh=Vehicle;tx=Treated\"}; unmapped values are kept), no custom step needed.",
      {"filename": {"type": "string"},
       "what": {"type": "string", "enum": ["animals", "medians", "km", "risk", "hazard_ratios", "tests", "rmst", "growth",
                                           "growth_available", "growth_locf", "growth_rates", "tgi", "waterfall",
                                           "body_weight", "synergy"]},
       "columns": {"description": "list of fields or {out: field} entries (or one {out: field} object)"},
       "dataset": DATASET_PARAM}, ["filename", "what"])
def survival_write_table(ws, filename, what, columns=None, dataset=None):
    from .tablecols import ColumnError, select_columns
    s = _sess(ws)
    df = s.table(what, dataset=dataset)
    if isinstance(columns, str) and columns.strip().startswith(("{", "[")):
        columns = json.loads(columns)
    if isinstance(columns, dict):
        columns = [columns]
    try:
        df = select_columns(df, list(df.columns), columns, what=what)
    except ColumnError as e:
        raise ToolError(str(e)) from None
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30)
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns),
            "rows_preview": head.astype(object).where(head.notna(), None).to_dict("records")}


# ------------------------------------------------------------------ the scientist's review
@tool("Pause for the scientist to confirm how events and censoring were read, before analysing (only when someone is "
      "there to answer): the event column and which values count as an event, each reason for removal with how it was "
      "coded, events and censored animals per group (and at the last follow-up time), the tumour volume formula and the "
      "data flags. The scientist approves, adjusts (invert the coding, decide each reason as event or censored, another "
      "volume formula or weight-loss limit) or rejects with a comment. Adjustments re-read the data and re-run every "
      "step; use the values from here on. Call it right after survival_load. With several datasets each one is "
      "reviewed in turn (or name one with dataset=).",
      {"note": {"type": "string", "description": "one or two sentences for the scientist: what to check"},
       "dataset": {"description": "the dataset to review (a name, a list or 'all'); default every dataset in turn"}})
def review_survival(ws, note=None, dataset=None):
    s = _sess(ws)
    if (ws.settings or {}).get("survival.review") is False:
        return {"decision": None, "instruction": "The scientist turned this review off in settings; continue."}
    names = s._targets(dataset if dataset not in (None, "") or len(s.datasets) <= 1 else "all")
    if len(names) > 1 or dataset == "all" or isinstance(dataset, list):
        return {"datasets": {n: _review_one(ws, s, note, n) for n in names}}
    return _review_one(ws, s, note, names[0])


def _review_one(ws, s, note, name):
    from .tools_review import NO_REVIEWER, _ask
    s.use(name)
    request = s.review_payload()
    if note:
        request["note"] = note
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "adjust":
        # every dataset is re-run, so the tables of every load step
        files = list(dict.fromkeys(f for o in s.ops if o["op"] == "load" for f in o.get("files") or []))
        paths = [ws.data_path(f) for f in files] or _paths(ws, None)
        before = {(f.code, tuple(f.samples), f.message) for f in s.all_findings()}
        try:
            changes, desc = s.apply_review(response, paths)
        except ValueError as e:
            raise ToolError(f"could not apply the review: {e}") from e
        new = _sync(ws, s, before)
        # kept as change dicts, so a new version made without the model (Adjust) applies the decision again
        ws.reviews[-1]["applied"] = (review_changes(response, **({"dataset": name, "files": s.datasets[name]["files"]}
                                                                 if s._tagged() else {})) if changes else [])
        (ws.out_dir / "reviews.json").write_text(json.dumps(ws.reviews, indent=1, default=str))
        out.update({"applied": changes, "data": desc,
                    "findings": [f.to_dict() | {"key": ws.findings.key(f)} for f in new],
                    "instruction": ("Applied as the scientist decided: the data were re-read and every step re-run. "
                                    "Use these values; say in the report what the scientist changed."
                                    if changes else "Nothing changed (the adjustment matched the current coding).")})
    elif response["decision"] == "reject":
        out["instruction"] = "Rejected: read the comment, fix the loading it points to, and call review_survival again."
    else:
        out["instruction"] = "Approved: the coding and endpoints are confirmed. Continue with the analysis."
    return out


INTERACTIVE_TOOLS.add("review_survival")
REVIEW_KEYS = ("invert_event", "event_values", "censor_values", "volume_formula", "weight_loss_limit_pct")


def review_changes(response, dataset=None, files=None):
    """A review_survival answer as change dicts for revise.regate (one 'survival_review' change). With several
    datasets the change names its dataset (target) and that dataset's files, and applies to its load only."""
    ch = {k: response[k] for k in REVIEW_KEYS if response.get(k) is not None}
    if response.get("reasons"):
        ch["reasons"] = {str(k): str(v) for k, v in response["reasons"].items()}
    dataset = dataset or response.get("dataset")
    if ch and dataset:
        ch.update(target=str(dataset), files=list(files or response.get("files") or []))
    return [{"kind": "survival_review", **ch}] if ch else []


def survival_change_hook(ws, name, args, changes):
    """revise.CHANGE_HOOKS entry: put the scientist's coding and endpoint decisions into the recorded survival_load."""
    if name != "survival_load":
        return None
    todo = [c for c in changes if c.get("kind") == "survival_review" and _review_applies(ws, args, c)]
    if not todo:
        return None
    from .revise import _change_key
    new = dict(args)
    for c in todo:
        for k in REVIEW_KEYS:
            if k in c:
                new[k] = c[k]
        if c.get("reasons"):
            new["event_reasons"] = sorted(r for r, v in c["reasons"].items() if v == "event")
            new["censor_reasons"] = sorted(r for r, v in c["reasons"].items() if v == "censored")
    return new, {_change_key(c) for c in todo}


def _review_applies(ws, args, c):
    """A review change for one dataset (target) applies to the survival_load of that dataset: named so, or loaded
    from the same files."""
    if not c.get("target"):
        return True
    if args.get("dataset"):
        return str(args["dataset"]) == c["target"]
    try:
        names = [str(p.relative_to(ws.data_dir)) for p in _paths(ws, args.get("files"))]
    except (ToolError, ValueError):
        return False
    return bool(c.get("files")) and names == list(c["files"])


def _change_line(c):
    parts = []
    if "invert_event" in c:
        parts.append("event coding inverted" if c["invert_event"] else "event coding as in the file")
    if c.get("reasons"):
        parts.append("reasons: " + ", ".join(f"{r} = {v}" for r, v in c["reasons"].items()))
    if c.get("volume_formula"):
        parts.append(f"volume = {VOLUME_FORMULAS.get(c['volume_formula'], (c['volume_formula'],))[0]}")
    if c.get("weight_loss_limit_pct") is not None:
        parts.append(f"weight-loss limit {c['weight_loss_limit_pct']}%")
    for k in ("event_values", "censor_values"):
        if c.get(k):
            parts.append(f"{k.replace('_', ' ')}: {', '.join(map(str, c[k]))}")
    return "survival review" + (f" ({c['target']})" if c.get("target") else "") + ": " + ("; ".join(parts) or "no change")


def _register_with_revise():
    """Register the change hook, its text, the review tool and the Adjust card with revise (as tools_platereader)."""
    import sys
    rev = sys.modules.get("benchanalyst.revise")
    if rev is not None and not hasattr(rev, "REVIEW_TOOLS"):   # revise mid-import: it registers us when complete
        return False
    from . import revise as rev
    if survival_change_hook not in rev.CHANGE_HOOKS:
        rev.CHANGE_HOOKS.append(survival_change_hook)
    rev.CHANGE_TEXT["survival_review"] = _change_line
    rev.SKIP_ON_REPLAY.add("review_survival")
    if not any(n == "review_survival" for n, _ in rev.REVIEW_TOOLS):
        rev.REVIEW_TOOLS = rev.REVIEW_TOOLS + (("review_survival", lambda ws: "survival" in ws.assays),)
    return True
# the review checkpoint an interactive survival analysis must offer before finish (tools.missing_reviews)
if not any(r[0] == "review_survival" for r in T.REVIEW_FOR):
    T.REVIEW_FOR = T.REVIEW_FOR + (("review_survival", "survival", "survival.review",
                                    lambda ws: "survival" in ws.assays),)


def _verify_hook(ws):
    """Keep stale survival/tumour findings out of the log at verify (the session is the source of truth)."""
    s = ws.assays.get("survival")
    if s is not None:
        _sync(ws, s)
    return []


T.verifier.VERIFY_HOOKS.append(_verify_hook)
_register_with_revise()
