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


@tool("Compare a per-sample value between groups with the test fixed by the design: two_group "
      "(Welch t), multi_group (ANOVA + Tukey), paired (paired t, by subject), repeated (mixed model, "
      "random intercept per subject), and the rank-based designs two_group_rank (Mann-Whitney U, "
      "Hodges-Lehmann shift), paired_rank (Wilcoxon signed-rank), multi_group_rank (Kruskal-Wallis + Dunn, "
      "Holm). Choose the design before looking at the p-value; every test run is logged, and re-testing "
      "the same value another way is flagged. Parametric designs also store a rank/permutation "
      "sensitivity result. value_id is an artifact ID with {sample} in it, e.g. "
      "flow/metric/pct_donor_of_live/{sample} or elisa/plate/{sample}/conc. Groups come from "
      "record_conditions. Excluded samples are left out. Fewer than 3 replicates per group: no test.",
      {"name": {"type": "string"}, "value_id": {"type": "string"},
       "group_field": {"type": "string"}, "design": {"type": "string", "enum": list(stats_mod.DESIGNS)},
       "subject_field": {"type": "string"},
       "order": {"type": "array", "items": {"type": "string"}, "description": "reference group first"}},
      ["name", "value_id", "group_field", "design"])
def compare_groups(ws, name, value_id, group_field, design, subject_field=None, order=None):
    if "{sample}" not in value_id:
        raise ToolError("value_id must contain {sample}")
    if not ws.conditions:
        raise ToolError("record_conditions first")
    values, groups, subjects, missing = {}, {}, {}, []
    for s, c in ws.conditions.items():
        if s in ws.excluded:
            continue
        a = ws.store.get(value_id.replace("{sample}", clean_id_part(s)))
        if a is None or a.kind != "number":
            missing.append(s)
            continue
        values[s] = a.value
        if group_field in c:
            groups[s] = c[group_field]
        if subject_field and subject_field in c:
            subjects[s] = c[subject_field]
    if not values:
        raise ToolError(f"no stored values match {value_id} for the recorded samples")
    res, found = stats_mod.compare(values, groups, design, subjects or None, order)
    ws.findings.extend(found)
    base = f"stats/{clean_id_part(name)}"
    prov = {"tool": "compare_groups", "value_id": value_id, "group_field": group_field, "design": design,
            "samples": sorted(values)}
    rank = design in stats_mod.RANK_DESIGNS
    for g, k in res["n"].items():
        ws.store.number(f"{base}/n/{clean_id_part(g)}", k, "samples", f"n in {g}", prov)
        if res["means"][g] is not None:
            ws.store.number(f"{base}/mean/{clean_id_part(g)}", res["means"][g], "", f"mean in {g}", prov)
        if rank and (res.get("medians") or {}).get(g) is not None:
            ws.store.number(f"{base}/median/{clean_id_part(g)}", res["medians"][g], "", f"median in {g}", prov)
    if res.get("tested"):
        ws.store.number(f"{base}/p", res["p"], "", f"p-value ({res['test']})", prov)
        eff = res["effect"]
        if "difference" in eff:
            est = f"{eff['estimate']}, " if eff.get("estimate") else ""
            for k in ("difference", "ci_low", "ci_high"):
                if eff[k] is not None:       # a rank interval is not defined at the smallest sample sizes
                    ws.store.number(f"{base}/{k}", eff[k], "", f"{k} ({est}{eff['contrast']})", prov)
            for k in ("hedges_g", "d_z", "rank_biserial"):
                if k in eff and not (isinstance(eff[k], float) and math.isnan(eff[k])):
                    ws.store.number(f"{base}/{k}", eff[k], "", k.replace("_", " ") if k == "rank_biserial" else k,
                                    prov)
        elif "eta_squared" in eff or "epsilon_squared" in eff:
            k0 = "eta_squared" if "eta_squared" in eff else "epsilon_squared"
            ws.store.number(f"{base}/{k0}", eff[k0], "", k0.replace("_", " "), prov)
            for pr in res.get("pairwise", []):
                c = clean_id_part(pr["contrast"].replace(" - ", "_vs_"))
                for k in ("difference", "ci_low", "ci_high", "p", "p_adj"):
                    if k in pr and pr[k] is not None and not (k == "p" and not rank):
                        ws.store.number(f"{base}/pairwise/{c}/{k}", pr[k], "",
                                        f"{'unadjusted p' if k == 'p' else k} ({pr['contrast']})", prov)
        else:
            for term, v in eff.items():
                t = clean_id_part(term)
                for k in ("coef", "ci_low", "ci_high", "p"):
                    ws.store.number(f"{base}/{t}/{k}", v[k], "", f"{k} of {term}", prov)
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
    ws.store.text(f"{base}/test", res.get("test", "not tested"), "statistical test", prov)
    from .stats_audit import log_test
    log_test(ws, name=name, p_id=f"{base}/p" if res.get("tested") else None, tool="compare_groups",
             value_id=value_id, group_field=group_field, design=design, test=res.get("test"), groups=groups,
             subjects=subjects, order=order, values=values, result=res)
    res["artifact_prefix"] = base
    if missing:
        res["no_value_for"] = missing
    res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in found]
    return res
