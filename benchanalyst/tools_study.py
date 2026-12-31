"""Tools about the study rather than one assay: sample conditions, questions to
the scientist, and group statistics.

Conditions (genotype, treatment, timepoint, subject, ...) are what the
statistics group by and what the lab knowledge base files each result under,
so the agent records them from the experiment sheet before any comparison.
"""

import math

import pandas as pd

from . import stats as stats_mod
from . import stats_audit  # noqa: F401  (registers the statistics checks as a verifier hook)
from .artifacts import clean_id_part
from .study_replay import recorded  # each call kept in the recipe, replayed by reproduce.py (study_replay.py)
from .tools import ToolError, tool

NO_ANSWER = ("Nobody can answer during this run. Make the most defensible assumption, say in the "
             "report that it is an assumption and what would change if it is wrong, and continue.")


def known_samples(ws):
    names = set()
    if ws.flow is not None:
        names |= set(ws.flow.samples)
    for p in ws.plates.values():
        if p.result:
            names |= {r["sample"] for r in p.result["samples"]}
    for sess in ws.assays.values():
        names |= set(getattr(sess, "sample_names", lambda: [])())
    return names


@tool("Record each sample's experimental conditions from the experiment sheet, e.g. "
      "{\"subject_05\": {\"genotype\": \"WT\", \"treatment\": \"vehicle\", \"subject\": \"mouse5\"}}. "
      "Statistics group by these fields and the lab knowledge base files results under them. "
      "Only record what the sheet says; use ask_user for anything missing.",
      {"conditions": {"type": "object", "additionalProperties": {"type": "object"}}}, ["conditions"])
@recorded
def record_conditions(ws, conditions):
    known = known_samples(ws)
    unknown = sorted(s for s in conditions if known and s not in known)
    for s, c in conditions.items():
        if not isinstance(c, dict):
            raise ToolError(f"conditions for {s} must be an object of field: value")
        ws.conditions.setdefault(str(s), {}).update({str(k): str(v) for k, v in c.items()})
    df = pd.DataFrame([{"sample": s, **c} for s, c in ws.conditions.items()])
    ws.store.table("study/conditions", df, "sample conditions from the experiment sheet")
    out = {"conditions": ws.conditions}
    if unknown:
        out["warning"] = (f"{unknown} are not sample names in the loaded data "
                          f"({sorted(known)}); check the spelling")
    return out


@tool("Ask the scientist a question when the sheet is missing something you need (which sample "
      "is the control, what a channel is, a dilution). Do not guess instead. In batch runs there "
      "may be no answer; then state your assumption in the report.",
      {"question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}}},
      ["question"])
def ask_user(ws, question, options=None):
    answer = ws.ask_handler(question, options) if ws.ask_handler else None
    ws.questions.append({"question": question, "options": options, "answer": answer})
    return {"answer": answer} if answer else {"answer": None, "instruction": NO_ANSWER}


CENSORED_STATUS = {"<lloq": "below", ">uloq": "above", "<lod": "below", "below lloq": "below", "above uloq": "above"}


def censored_side(ws, value_aid):
    """{"side": "below" | "above", "limit": number or None} when the sample has no number at value_aid because the
    assay stored it as outside the quantifiable range (a sibling .../status text "<LLOQ" or ">ULOQ"), else None.
    The limit is the sample's LLOQ / ULOQ with its dilution applied: from the status artifact's provenance (lloq,
    uloq), else the nearest stored .../lloq or .../uloq above it times the provenance's dilution (1 if none)."""
    parent = value_aid.rsplit("/", 1)[0]
    st = ws.store.get(f"{parent}/status")
    if st is None or st.kind != "text":
        return None
    side = CENSORED_STATUS.get(str(st.value).strip().lower())
    if side is None:
        return None
    key = "lloq" if side == "below" else "uloq"
    prov = st.provenance or {}
    lim = prov.get(key)
    if lim is None:
        segs = parent.split("/")
        for i in range(len(segs) - 1, 0, -1):
            a = ws.store.get("/".join(segs[:i]) + f"/{key}")
            if a is not None and a.kind == "number":
                lim = float(a.value) * float(prov.get("dilution") or 1.0)
                break
    try:
        lim = float(lim) if lim is not None and math.isfinite(float(lim)) else None
    except (TypeError, ValueError):
        lim = None
    return {"side": side, "limit": lim}


@tool("Compare a per-sample value between groups with the test fixed by the design: two_group "
      "(Welch t), multi_group (ANOVA + Tukey), paired (paired t, by subject), repeated (mixed model, "
      "random intercept per subject), and the rank-based designs two_group_rank (Mann-Whitney U, "
      "Hodges-Lehmann shift), paired_rank (Wilcoxon signed-rank), multi_group_rank (Kruskal-Wallis + Dunn, "
      "Holm). Choose the design before looking at the p-value; every test run is logged, and re-testing "
      "the same value another way is flagged. Parametric designs also store a rank/permutation "
      "sensitivity result. value_id is an artifact ID with {sample} in it, e.g. "
      "flow/metric/pct_donor_of_live/{sample} or elisa/plate/{sample}/conc. Groups come from "
      "record_conditions. Excluded samples are left out. Fewer than 3 replicates per group: no test. "
      "transform (log, log2, log10, logit) sets the scale of the test; samples stored as <LLOQ/>ULOQ are handled "
      "by censored (default rank; tobit models them as censored).",
      {"name": {"type": "string"}, "value_id": {"type": "string"},
       "group_field": {"type": "string"}, "design": {"type": "string", "enum": list(stats_mod.DESIGNS)},
       "subject_field": {"type": "string"},
       "order": {"type": "array", "items": {"type": "string"}, "description": "reference group first"},
       "transform": {"type": "string", "enum": list(stats_mod.TRANSFORMS),
                     "description": "scale of the test, decided on scale grounds before testing: log/log2/log10 for "
                                    "concentrations, ratios, fold changes (values must be > 0; differences come back "
                                    "as ratios with CIs); logit for fractions or percentages (odds ratios). "
                                    "Default none"},
       "censored": {"type": "string", "enum": list(stats_mod.CENSOR_METHODS),
                    "description": "samples stored as <LLOQ / >ULOQ: rank (default when any: rank-based test with "
                                   "them tied at the bottom/top), half_lloq (LLOQ/2, with a sensitivity check at 0 "
                                   "and the LLOQ), tobit (two_group / multi_group: a censored normal model of the "
                                   "group differences, likelihood-ratio p with a small-sample F reference, Wald CIs; "
                                   "paired / repeated: the same with a random intercept per subject; "
                                   "on the log scale with a log "
                                   "transform; needs each sample's limit), exclude (leave them out: biased, "
                                   "flagged)"},
       "df_method": {"type": "string", "enum": list(stats_mod.DF_METHODS),
                     "description": "design repeated only: the mixed model's degrees of freedom. satterthwaite "
                                    "(default); kenward_roger (also adjusts the standard errors; preferred for few "
                                    "subjects with unbalanced or missing data); between_within (conservative "
                                    "count)"}},
      ["name", "value_id", "group_field", "design"])
@recorded
def compare_groups(ws, name, value_id, group_field, design, subject_field=None, order=None, transform=None,
                   censored=None, df_method=None):
    if "{sample}" not in value_id:
        raise ToolError("value_id must contain {sample}")
    if not ws.conditions:
        raise ToolError("record_conditions first")
    values, groups, subjects, missing, cens = {}, {}, {}, [], {}
    for s, c in ws.conditions.items():
        if s in ws.excluded:
            continue
        aid = value_id.replace("{sample}", clean_id_part(s))
        a = ws.store.get(aid)
        if a is None or a.kind != "number":
            side = censored_side(ws, aid)
            if side is None:
                missing.append(s)
                continue
            cens[s] = side
        else:
            values[s] = a.value
        if group_field in c:
            groups[s] = c[group_field]
        if subject_field and subject_field in c:
            subjects[s] = c[subject_field]
    if not values:
        raise ToolError(f"no stored values match {value_id} for the recorded samples")
    try:
        if cens:
            res, found = stats_mod.compare_censored(values, cens, groups, design, subjects or None, order,
                                                    transform or "none", censored, df_method=df_method)
        else:
            res, found = stats_mod.compare(values, groups, design, subjects or None, order, transform or "none",
                                           df_method=df_method)
    except stats_mod.StatsError as e:
        raise ToolError(str(e)) from e
    ws.findings.extend(found)
    base = f"stats/{clean_id_part(name)}"
    used = res.get("design", design)
    prov = {"tool": "compare_groups", "value_id": value_id, "group_field": group_field, "design": used,
            "samples": sorted(values)}
    if transform and transform != "none":
        prov["transform"] = transform
    if df_method:
        prov["df_method"] = df_method
    if res.get("censored"):
        prov.update(censored=res["censored"]["method"], censored_samples=sorted(cens))
    rank = used in stats_mod.RANK_DESIGNS
    tinfo = res.get("transform")
    on = f" ({tinfo['transform']} scale)" if tinfo else ""
    est = " (Tobit model estimate)" if (res.get("censored") or {}).get("method") == "tobit" else ""
    for g, k in res["n"].items():
        ws.store.number(f"{base}/n/{clean_id_part(g)}", k, "samples", f"n in {g}", prov)
        if tinfo:       # the mean stays the plain mean of the values; the test's scale gets its own IDs
            if (res.get("raw_means") or {}).get(g) is not None:
                ws.store.number(f"{base}/mean/{clean_id_part(g)}", res["raw_means"][g], "", f"mean in {g}", prov)
            if res["means"][g] is not None:
                ws.store.number(f"{base}/transformed_mean/{clean_id_part(g)}", res["means"][g], "",
                                f"mean in {g}{on}{est}", prov)
                bm = "geometric mean" if tinfo["transform"] != "logit" else "back-transformed mean of the logits"
                ws.store.number(f"{base}/{'geometric_mean' if tinfo['transform'] != 'logit' else 'back_mean'}/"
                                f"{clean_id_part(g)}", res["back_means"][g], "", f"{bm} in {g}{est}", prov)
        elif res["means"][g] is not None:
            ws.store.number(f"{base}/mean/{clean_id_part(g)}", res["means"][g], "", f"mean in {g}{est}", prov)
        if rank and (res.get("medians") or {}).get(g) is not None:
            ws.store.number(f"{base}/median/{clean_id_part(g)}", res["medians"][g], "", f"median in {g}{on}", prov)
    if res.get("tested"):
        ws.store.number(f"{base}/p", res["p"], "", f"p-value ({res['test']})", prov)
        eff = res["effect"]
        if "difference" in eff:
            est = f"{eff['estimate']}, " if eff.get("estimate") else ""
            for k in ("difference", "ci_low", "ci_high"):
                if eff[k] is not None:       # a rank interval is not defined at the smallest sample sizes
                    ws.store.number(f"{base}/{k}", eff[k], "", f"{k} ({est}{eff['contrast']}){on}", prov)
            for k in ("ratio", "ratio_ci_low", "ratio_ci_high"):
                if eff.get(k) is not None:
                    ws.store.number(f"{base}/{k}", eff[k], "", f"{k.replace('ratio', tinfo['effect'])} "
                                    f"({eff['contrast']}, back-transformed)", prov)
            for k in ("hedges_g", "d_z", "rank_biserial"):
                if k in eff and not (isinstance(eff[k], float) and math.isnan(eff[k])):
                    ws.store.number(f"{base}/{k}", eff[k], "", k.replace("_", " ") if k == "rank_biserial" else k,
                                    prov)
        elif "eta_squared" in eff or "epsilon_squared" in eff or res.get("pairwise") is not None:
            k0 = "eta_squared" if "eta_squared" in eff else "epsilon_squared" if "epsilon_squared" in eff else None
            if k0:
                ws.store.number(f"{base}/{k0}", eff[k0], "", k0.replace("_", " "), prov)
            for pr in res.get("pairwise", []):
                c = clean_id_part(pr["contrast"].replace(" - ", "_vs_"))
                for k in ("difference", "ci_low", "ci_high", "p", "p_adj", "ratio", "ratio_ci_low", "ratio_ci_high"):
                    if k in pr and pr[k] is not None and not (k == "p" and not rank):
                        lab = ("unadjusted p" if k == "p" else k.replace("ratio", tinfo["effect"]) if "ratio" in k
                               else k)
                        ws.store.number(f"{base}/pairwise/{c}/{k}", pr[k], "", f"{lab} ({pr['contrast']})", prov)
        else:
            for term, v in eff.items():
                t = clean_id_part(term)
                for k in ("coef", "ci_low", "ci_high", "p"):
                    ws.store.number(f"{base}/{t}/{k}", v[k], "", f"{k} of {term}"
                                    + (" (t reference)" if k in ("p", "ci_low", "ci_high") and "df" in v else ""), prov)
                for k in ("p_z", "df", "ratio", "ratio_ci_low", "ratio_ci_high"):
                    if v.get(k) is not None:
                        lab = {"p_z": f"Wald z p of {term} (large-sample)", "df": f"t degrees of freedom of {term}"}
                        ws.store.number(f"{base}/{t}/{k}", v[k], "", lab.get(k) or
                                        f"{k.replace('ratio', tinfo['effect'])} of {term} (back-transformed)", prov)
            if res.get("inference"):
                ws.store.text(f"{base}/inference", res["inference"], "how the mixed model's p-values are computed",
                              prov)
        for g, v in (res.get("normality") or {}).items():
            ws.store.number(f"{base}/normality_p/{clean_id_part(g)}", v, "",
                            f"Shapiro-Wilk normality p ({'within-pair differences' if g == 'differences' else g})", prov)
        if res.get("min_attainable_p") is not None:
            ws.store.number(f"{base}/min_attainable_p", res["min_attainable_p"], "",
                            "smallest p this rank test can give at these sample sizes", prov)
        sens = res.get("sensitivity") or {}
        for k, v in sens.items():          # the rank / permutation counterpart, next to the main result
            if isinstance(v, str):
                ws.store.text(f"{base}/sensitivity/{k}", v, f"sensitivity analysis: {k.replace('_', ' ')}", prov)
            elif v is not None and math.isfinite(v):
                ws.store.number(f"{base}/sensitivity/{k}", v, "", f"sensitivity analysis: {k.replace('_', ' ')}",
                                prov)
    if tinfo:
        ws.store.text(f"{base}/transform", tinfo["sentence"], "scale of the test", prov)
    cz = res.get("censored")
    if cz:
        for g, d in cz["per_group"].items():
            for side in ("below", "above"):
                if d[side]:
                    ws.store.number(f"{base}/censored/{clean_id_part(g)}/n_{side}", d[side], "samples",
                                    f"samples {side} the quantifiable range in {g}", prov)
        ws.store.text(f"{base}/censored/method", cz["method"] + (f": {cz['note']}" if cz.get("note") else ""),
                      "how values outside the quantifiable range were handled", prov)
        for k, v in (cz.get("sensitivity") or {}).items():
            if isinstance(v, float) and math.isfinite(v):
                ws.store.number(f"{base}/censored/{k}", v, "", f"p with censored values at "
                                f"{'0' if k == 'p_at_zero' else 'the LLOQ'} (sensitivity)", prov)
        for k, lab in (("lr_statistic", "Tobit likelihood-ratio chi-square"), ("lr_df", "Tobit likelihood-ratio df"),
                       ("p_chisq", "Tobit likelihood-ratio p, chi-square reference (large-sample)"),
                       ("f_df2", "denominator df of the Tobit F reference"), ("sigma", f"Tobit model SD{on}"),
                       ("sigma_subject", f"Tobit model between-subject SD{on}")):
            if isinstance(cz.get(k), (int, float)) and math.isfinite(cz[k]):
                ws.store.number(f"{base}/censored/{k}", cz[k], "", lab, prov)
    ws.store.text(f"{base}/test", res.get("test", "not tested"), "statistical test", prov)
    from .stats_audit import log_test
    log_test(ws, name=name, p_id=f"{base}/p" if res.get("tested") else None, tool="compare_groups",
             value_id=value_id, group_field=group_field, design=used, test=res.get("test"), groups=groups,
             subjects=subjects, order=order, values=res.get("values_used") or values, result=res)
    res.pop("values_used", None)
    res["artifact_prefix"] = base
    if missing:
        res["no_value_for"] = missing
    res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in found]
    return res
