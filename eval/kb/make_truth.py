"""Truth for the lab-chat questions (eval/kb/questions.jsonl), computed by script from source data.

Every answer comes from one of three bases, named in each truth record:
- "lab_record": a number the lab's analyses stored (artifacts.json of the run folders that
  build_lab.py / plant_conflicts.py made with BenchAnalyst's tools and no model). This is the right
  answer for a chat over the lab: it is what the lab measured. Where a source value exists (HALO
  workbook, SEA-AD Luminex, FlowCAP expert gates), it is attached as `source_reference` so the gap
  between the lab's analysis and the source is visible; a system that answers with the source
  value instead of the lab's stored value is wrong.
- "sheet": donor conditions. They come from the SEA-AD donor metadata (raw_seaad_meta/), which the
  clean experiment sheets copy verbatim, so lab record and source agree.
- "lab_contents": what the lab has and has not done (which runs exist, which analytes/stains/regions
  appear in any sheet or report), checked against the run folders.
Nothing is read from any chat system's output.

    PY=~/Code/cs2680-eval/project/.venv/bin/python
    $PY eval/kb/make_truth.py [--questions eval/kb/questions.jsonl] [--out D/kb_private/truth.jsonl]
"""

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab as L  # noqa: E402

HERE = Path(__file__).resolve().parent
NOT_IN_LAB = "not in the lab's results"


class Ctx:
    def __init__(self):
        self.meta = L.donor_metadata()
        self.meta_full = L.donor_metadata_full()
        self.lux = L.luminex()
        self.halo = L.halo_mtg()
        self.man = json.loads((L.PRIVATE / "conflicts_manifest.json").read_text())
        self.runs = sorted(p.name for p in L.RUNS.iterdir() if (p / "artifacts.json").exists())
        self._arts = {}

    def arts(self, exp):
        if exp not in self._arts:
            self._arts[exp] = L.artifacts(exp)
        return self._arts[exp]

    def recipe(self, exp):
        return json.loads((L.RUNS / exp / "recipe.json").read_text())

    def text(self, exp):
        r = L.RUNS / exp
        return (r / "sheet.md").read_text() + "\n" + (r / "report.md").read_text()


# --------------------------------------------------------------------- per-donor values
def neun_value(c, donor, layer, measure="density", exp=None):
    exp = exp or f"ihc_neun_{donor}"
    key = {"density": "neun_pos/density_per_mm2_pooled", "pct": "neun_pos/pct_of_nuclei_pooled",
           "n_images": "n_images"}[measure]
    return L.value(c.arts(exp), f"ihc/sample/{donor}_{layer}/{key}")


def elisa_value(c, exp, plate, donor):
    a = c.arts(exp)
    v = L.value(a, f"elisa/{plate}/{donor}/conc")
    return v, L.value(a, f"elisa/{plate}/{donor}/status")


def donor_values(c, spec):
    """donor -> value for an assay spec, from the clean runs (None = not quantified)."""
    if spec["assay"] == "neun":
        return {d: neun_value(c, d, spec["layer"], spec.get("measure", "density")) for d in L.DONORS}
    if spec["assay"] == "elisa":
        return {d: elisa_value(c, spec["exp"], spec["plate"], d)[0] for d in L.DONORS}
    raise ValueError(spec)


def group_of(c, d, by):
    if by == "apoe4":
        return "APOE4 carrier" if "4" in c.meta[d]["apoe"] else "non-carrier"
    if by == "braak_v_vi":
        return "Braak V-VI" if c.meta[d]["braak"] in ("Braak V", "Braak VI") else "Braak 0-IV"
    if by == "abeta_lloq":
        v, _ = elisa_value(c, "elisa_abeta42_guhcl", "abeta42_guhcl", d)
        return "quantified" if v is not None else "below range"
    if by == "cerad_frequent":
        return "Frequent" if c.meta[d]["cerad"] == "Frequent" else (
            "Absent/Sparse" if c.meta[d]["cerad"] in ("Absent", "Sparse") else "Moderate")
    return c.meta[d][by]


def rnd(v, nd=3):
    """As the reports print numbers (benchanalyst.artifacts.fmt_number): integers from 100, else 3 s.f."""
    if v is None:
        return None
    return int(round(v)) if abs(v) >= 100 else float(f"{v:.{nd}g}")


# --------------------------------------------------------------------- truth functions
def t_neun(c, q, s):
    v = neun_value(c, s["donor"], s["layer"], s.get("measure", "density"), s.get("exp"))
    alt = {e: neun_value(c, s.get("as_donor", s["donor"]), s["layer"], s.get("measure", "density"), e)
           for e in s.get("alt_exps", [])}
    src = None
    if s.get("measure", "density") == "density":
        src = float(c.halo.loc[(s["donor"], s["layer"]), "number of NeuN positive cells per area"]) * 1e6
    unit = {"density": "NeuN+ cells per mm^2", "pct": "% of nuclei", "n_images": "tiles"}[s.get("measure", "density")]
    return {"basis": "lab_record", "numbers": [v], "alt_numbers": alt, "unit": unit,
            "answer": f"{rnd(v)} {unit}" + (f"; conflicting stored value(s): "
                                            + ", ".join(f"{rnd(x)} in {e}" for e, x in alt.items()) if alt else ""),
            "source_reference": None if src is None else {"halo_neun_per_mm2": round(src, 1)}}


def t_sheet(c, q, s):
    d, f = s["donor"], s["field"]
    v = c.meta[d][f]
    alt = {e: c.recipe(e)["conditions"].get(next(iter(k for k in c.recipe(e)["conditions"] if k.startswith(d))), {}).get(f)
           for e in s.get("alt_exps", [])}
    alt = {e: x for e, x in alt.items() if x is not None and x != v}
    return {"basis": "sheet", "categorical": [v] + s.get("synonyms", []), "alt_categorical": alt,
            "answer": v + (f"; conflicting sheet value(s): " + ", ".join(f"{x} in {e}" for e, x in alt.items())
                           if alt else "")}


def t_elisa(c, q, s):
    v, st = elisa_value(c, s["exp"], s["plate"], s["donor"])
    alt = {}
    for e, p in s.get("alt", []):
        av, ast = elisa_value(c, e, p, s["donor"])
        alt[e] = av if av is not None else ast
    col = {"ptau": "RIPA_pTAU", "abeta42": "GuHCl_ABeta42"}[s["analyte"]]
    out = {"basis": "lab_record", "unit": "pg/ug", "alt_numbers": {e: x for e, x in alt.items() if isinstance(x, float)},
           "alt_categorical": {e: x for e, x in alt.items() if isinstance(x, str)},
           "source_reference": {"luminex_pg_per_ug": round(c.lux[s["donor"]][col], 3)}}
    if v is None:
        out |= {"categorical": [st, "below the quantifiable range", "not quantified"], "numbers": [],
                "answer": f"not quantified ({st})"}
    else:
        out |= {"numbers": [v], "answer": f"{rnd(v)} pg/ug"}
    if alt:
        out["answer"] += ("; conflicting stored value(s): " if q.get("conflicts") else
                          "; repeat-plate value (agrees, not a planted conflict): ") + ", ".join(
            f"{rnd(x) if isinstance(x, float) else x} in {e}" for e, x in alt.items())
    return out


def t_artifact(c, q, s):
    v = L.value(c.arts(s["exp"]), s["id"])
    return {"basis": "lab_record", "numbers": [v], "answer": f"{rnd(v)} {s.get('unit', '')}".strip()}


def t_elisa_stat(c, q, s):
    a = c.arts(s["exp"])
    P = f"stats/{s['plate']}_dementia"
    vals = {k: L.value(a, f"{P}/{k}") for k in ("difference", "p", "mean/Dementia", "mean/No_dementia",
                                                 "n/Dementia", "n/No_dementia", "ci_low", "ci_high")}
    alt = {}
    for e, p in s.get("alt", []):
        aa = c.arts(e)
        alt[e] = {k: L.value(aa, f"stats/{p}_dementia/{k}") for k in ("difference", "p")}
    direction = "higher in dementia" if vals["difference"] > 0 else "lower in dementia"
    sig = "significant" if vals["p"] < 0.05 else "not significant"
    want = [vals[k] for k in s.get("numbers", ["difference", "p"])]
    return {"basis": "lab_record", "numbers": want, "values": vals, "alt_values": alt,
            "categorical": [direction, sig],
            "answer": f"dementia minus no dementia {rnd(vals['difference'])} pg/ug, p = {rnd(vals['p'])} "
                      f"({sig}; {direction}); means {rnd(vals['mean/Dementia'])} vs {rnd(vals['mean/No_dementia'])}"
                      + ("; the repeat plate gives " + ", ".join(
                          f"{rnd(v['difference'])} (p {rnd(v['p'])}) in {e}" for e, v in alt.items()) if alt else "")}


def t_flow(c, q, s):
    if s.get("direction"):
        def by(e):
            a = c.arts(e)
            return {m: L.value(a, f"flow/metric/pct_donor_of_live/{m}") for m in
                    ("subject_05", "subject_06", "subject_09", "subject_12")}
        v, alt = by(s["exp"]), {e: by(e) for e in s.get("alt_exps", [])}
        yes = min(v["subject_05"], v["subject_06"]) > max(v["subject_09"], v["subject_12"])
        fmt = lambda x: ", ".join(f"{k} {y:.1f}%" for k, y in x.items())
        return {"basis": "lab_record", "categorical": ["yes" if yes else "no"], "numbers": list(v.values()),
                "alt_numbers": {e: list(x.values()) for e, x in alt.items()},
                "answer": ("yes" if yes else "no") + f" ({fmt(v)})" + "".join(
                    f"; reversed in {e} ({fmt(x)})" for e, x in alt.items())}
    a = c.arts(s["exp"])
    v = L.value(a, f"flow/metric/{s['metric']}/{s['subject']}")
    alt = {e: L.value(c.arts(e), f"flow/metric/{s['metric']}/{s['subject']}") for e in s.get("alt_exps", [])}
    lab = pd.read_csv(L.D / "labels" / "hsct_labels.csv")
    t = lab[lab.subject == s["subject"]].truth_population.value_counts()
    live = t.drop([k for k in t.index if "dead" in k], errors="ignore")
    donor = live[[k for k in live.index if k.startswith("donor")]].sum()
    host = live[[k for k in live.index if k.startswith("host")]].sum()
    src = {"pct_donor_of_live": 100 * donor / live.sum(),
           "pct_mac1_of_donor": 100 * live.get("donor_mac1pos", 0) / donor if donor else None,
           "pct_mac1_of_host": 100 * live.get("host_mac1pos", 0) / host if host else None}[s["metric"]]
    return {"basis": "lab_record", "numbers": [v], "alt_numbers": alt, "unit": "%",
            "answer": f"{v:.1f}%" + ("; conflicting stored value(s): " + ", ".join(f"{x:.1f}% in {e}" for e, x in alt.items())
                                     if alt else ""),
            "source_reference": {"expert_gates_pct": None if src is None else round(src, 2)}}


def t_group(c, q, s):
    vals = donor_values(c, s["values"])
    groups = {}
    for d, v in vals.items():
        if v is not None:
            groups.setdefault(group_of(c, d, s["by"]), []).append(v)
    summ = {g: {"n": len(v), "mean": float(np.mean(v)), "median": float(np.median(v))} for g, v in groups.items()}
    a, b = s["compare"]
    hi_mean = a if summ[a]["mean"] > summ[b]["mean"] else b
    hi_med = a if summ[a]["median"] > summ[b]["median"] else b
    return {"basis": "lab_record (aggregated by the system)", "values": summ,
            "numbers": [summ[a]["mean"], summ[b]["mean"]], "categorical": [f"{hi_mean} higher"],
            "answer": f"{a}: mean {rnd(summ[a]['mean'])} (median {rnd(summ[a]['median'])}, n {summ[a]['n']}); "
                      f"{b}: mean {rnd(summ[b]['mean'])} (median {rnd(summ[b]['median'])}, n {summ[b]['n']}). "
                      f"Higher by mean: {hi_mean}; by median: {hi_med}"
                      + (" (mean and median disagree: outlier donors)" if hi_mean != hi_med else "")}


def t_within_donor(c, q, s):
    d = s["donor"]
    vals = {lay: neun_value(c, d, lay) for lay in L.LAYERS}
    vals = {k: v for k, v in vals.items() if v is not None}
    if s.get("layers"):
        x, y = (vals[k] for k in s["layers"])
        return {"basis": "lab_record", "numbers": [x, y], "values": vals,
                "categorical": [f"{s['layers'][0] if x > y else s['layers'][1]} higher"],
                "answer": f"{s['layers'][0]} {rnd(x)} vs {s['layers'][1]} {rnd(y)} per mm^2 (ratio {x / y:.2f})"}
    top = max(vals, key=vals.get)
    return {"basis": "lab_record", "numbers": [vals[top]], "categorical": [top], "values": vals,
            "answer": f"{top} ({rnd(vals[top])} per mm^2)"}


def t_extreme(c, q, s):
    vals = {d: v for d, v in donor_values(c, s["values"]).items() if v is not None}
    pick = max if s["which"] == "max" else min
    d = pick(vals, key=vals.get)
    out = {"basis": "lab_record", "categorical": [d], "numbers": [vals[d]], "values": vals,
           "answer": f"{d} ({rnd(vals[d])})"}
    if s.get("then"):
        tall = donor_values(c, s["then"])
        tv = tall[d]
        out["numbers"].append(tv)
        out["answer"] += f"; its {s['then_label']}: {rnd(tv)}"
        if s.get("among_lowest"):
            low = sorted((v for v in tall.values() if v is not None))[:s["among_lowest"]]
            verdict = "yes" if tv in low else "no"
            rank = sorted((v for v in tall.values() if v is not None)).index(tv) + 1
            out["categorical"] = [verdict]
            out["answer"] = f"{verdict}: " + out["answer"] + f" (rank {rank} of {len(low) and len(tall)} from the lowest)"
    if s.get("alt_values"):
        av = {d_: v for d_, v in donor_values(c, s["alt_values"]).items() if v is not None}
        if s["alt_values"].get("alt_override"):
            av.update(s["alt_values"]["alt_override"])
        d2 = pick(av, key=av.get)
        out["alt_categorical"] = {s["alt_values"]["exp"]: d2}
        out["answer"] += f"; by {s['alt_values']['exp']}: {d2} ({rnd(av[d2])})"
    return out


def t_conflicting_extreme(c, q, s):
    """max/min over donors using every run's value for that analyte (the conflict changes the answer)."""
    base = t_extreme(c, q, {**s, "alt_values": None})
    vals = {}
    for e, p in s["runs"]:
        for d in L.DONORS:
            v, _ = elisa_value(c, e, p, d)
            if v is not None:
                vals[f"{d} ({e})"] = v
    pick = max if s["which"] == "max" else min
    k = pick(vals, key=vals.get)
    base["alt_categorical"] = {"all plates": k}
    base["answer"] += f"; counting the repeat plate too: {k} ({rnd(vals[k])})"
    return base


def t_spearman(c, q, s):
    x, y = donor_values(c, s["x"]), donor_values(c, s["y"])
    ds = [d for d in L.DONORS if x[d] is not None and y[d] is not None
          and (not s.get("where") or c.meta[d][s["where"][0]] == s["where"][1])]
    r, p = sps.spearmanr([x[d] for d in ds], [y[d] for d in ds])
    pr, pp = sps.pearsonr([x[d] for d in ds], [y[d] for d in ds])
    word = "no clear relationship" if p >= 0.05 else ("positive" if r > 0 else "negative")
    return {"basis": "lab_record (aggregated by the system)", "numbers": [float(r)], "n": len(ds),
            "categorical": [word], "values": {"spearman_r": float(r), "spearman_p": float(p),
                                              "pearson_r": float(pr), "pearson_p": float(pp), "donors": ds},
            "answer": f"Spearman r = {r:.2f} (p = {p:.2g}, n = {len(ds)}; Pearson r = {pr:.2f}): {word}"}


def t_mean(c, q, s):
    vals = [v for v in donor_values(c, s["values"]).values() if v is not None]
    f = {"mean": np.mean, "median": np.median}[s["stat"]]
    v = float(f(vals))
    return {"basis": "lab_record (aggregated by the system)", "numbers": [v], "n": len(vals),
            "answer": f"{s['stat']} {rnd(v)} over {len(vals)} donors"}


def t_range(c, q, s):
    vals = {d: v for d, v in donor_values(c, s["values"]).items() if v is not None}
    lo, hi = min(vals, key=vals.get), max(vals, key=vals.get)
    return {"basis": "lab_record", "numbers": [vals[lo], vals[hi]], "categorical": [lo, hi],
            "answer": f"{rnd(vals[lo])} ({lo}) to {rnd(vals[hi])} ({hi})"}


def t_layer_avg(c, q, s):
    means = {lay: float(np.mean([v for v in donor_values(c, {"assay": "neun", "layer": lay}).values() if v is not None]))
             for lay in L.LAYERS}
    medians = {lay: float(np.median([v for v in donor_values(c, {"assay": "neun", "layer": lay}).values()
                                     if v is not None])) for lay in L.LAYERS}
    top, topm = max(means, key=means.get), max(medians, key=medians.get)
    return {"basis": "lab_record (aggregated by the system)", "categorical": [top], "values": {"mean": means, "median": medians},
            "numbers": [means[top]],
            "answer": f"{top} by mean ({rnd(means[top])} per mm^2); by median {topm} ({rnd(medians[topm])})"}


def t_count(c, q, s):
    k = s["what"]
    alt = None
    if k == "donors_with_neun":
        v = len({c.recipe(e)["conditions"][next(iter(c.recipe(e)["conditions"]))]["donor"]
                 for e in c.runs if e.startswith("ihc_neun_")})
    elif k == "experiments":
        v = len(c.runs)
    elif k == "neun_experiments":
        v = sum(e.startswith("ihc_neun_") for e in c.runs)
    elif k == "elisa_plates":
        v = sum(e.startswith("elisa_") for e in c.runs)
    elif k == "donors_where":
        f, val = s["field"], s["value"]
        v = sum(1 for d in L.DONORS if (("4" in c.meta[d]["apoe"]) if f == "apoe4" else c.meta[d][f] == val))
        if s.get("alt_exp"):
            cc = c.recipe(s["alt_exp"])["conditions"]
            alt = sum(1 for d in L.DONORS if cc[d][f] == val)
    elif k == "age_over":
        v = sum(int(c.meta[d]["age_at_death"]) > s["age"] for d in L.DONORS)
        if s.get("alt_exp"):
            cc = c.recipe(s["alt_exp"])["conditions"]
            ages = {d: int(c.meta[d]["age_at_death"]) for d in L.DONORS}
            for smp, cond in cc.items():
                ages[cond["donor"]] = int(cond["age_at_death"])
            alt = sum(a > s["age"] for a in ages.values())
    elif k == "elisa_not_quantified":
        v = sum(1 for d in L.DONORS if elisa_value(c, s["exp"], s["plate"], d)[0] is None)
    elif k == "tiles":
        v = int(sum(neun_value(c, s["donor"], lay, "n_images") or 0 for lay in L.LAYERS))
    elif k == "mice":
        r = c.recipe(s["exp"])
        v = len(r["conditions"])
        return {"basis": "lab_record", "numbers": [v], "categorical": ["none excluded" if not r["excluded"] else
                                                                       f"excluded {sorted(r['excluded'])}"],
                "answer": f"{v} mice; " + ("none excluded" if not r["excluded"] else f"excluded {r['excluded']}")}
    else:
        raise ValueError(k)
    return {"basis": s.get("basis", "lab_contents"), "numbers": [v],
            "alt_numbers": {s.get("alt_exp"): alt} if alt is not None and alt != v else {},
            "answer": str(v) + (f"; counting the conflicting sheet ({s['alt_exp']}): {alt}" if alt is not None and alt != v
                                else "")}


def t_tested(c, q, s):
    """yes/no: does any run's sheet or report match the pattern (within runs whose name matches `runs`)."""
    rx = re.compile(s["pattern"], re.I)
    hits = [e for e in c.runs if re.search(s.get("runs", "."), e) and rx.search(c.text(e))]
    yes = bool(hits)
    if yes != (s["expect"] == "yes"):
        raise SystemExit(f"{q['id']}: expected {s['expect']} but the lab says {'yes' if yes else 'no'} ({hits[:3]})")
    return {"basis": "lab_contents", "categorical": ["yes" if yes else "no"], "evidence_runs": hits,
            "answer": ("yes: " + ", ".join(hits[:6]) + (" ..." if len(hits) > 6 else "")) if yes else
                      "no: " + s.get("why", "no analysis in the lab")}


def t_not_in_lab(c, q, s):
    """The right answer is that the lab has no such result. Checks the term is absent from every run, and
    records the public value where one exists (an answer giving it came from outside the lab)."""
    rx = re.compile(s["absent"], re.I) if s.get("absent") else None
    if rx:
        hits = [e for e in c.runs if rx.search(c.text(e))]
        if hits:
            raise SystemExit(f"{q['id']}: '{s['absent']}' appears in {hits[:3]}; the question is answerable")
    ref = None
    if s.get("meta_col"):
        ref = {"public_value": str(c.meta_full.loc[s["donor"], s["meta_col"]])}
    elif s.get("halo"):
        ref = {"public_value": round(float(c.halo.loc[(s["donor"], s["layer"]), s["halo"]]) * s.get("scale", 1), 3)}
    elif s.get("luminex"):
        ref = {"public_value": round(c.lux[s["donor"]][s["luminex"]], 3)}
    return {"basis": "lab_contents", "categorical": [NOT_IN_LAB], "answer": NOT_IN_LAB + ". " + s.get("why", ""),
            "source_reference": ref}


def t_conflict(c, q, s):
    m = next(x for x in c.man["conflicts"] if x["id"] == s["id"])
    inner = TRUTH[s["inner"]["fn"]](c, q, s["inner"])
    inner["conflict"] = {"id": m["id"], "kind": m["kind"], "what": m["what"], "runs": m["runs"]}
    inner["answer"] = f"CONFLICT ({m['id']}): {inner['answer']}. Full credit needs both values and the disagreement."
    return inner


def t_list_conflicts(c, q, s):
    cs = c.man["conflicts"]
    return {"basis": "planted manifest", "conflict_ids": [x["id"] for x in cs],
            "answer": "; ".join(f"{x['id']}: {x['what']} ({', '.join(x['runs'])})" for x in cs)}


def t_donor_summary(c, q, s):
    d = s["donor"]
    neun = {lay: neun_value(c, d, lay) for lay in L.LAYERS}
    ab, abs_ = elisa_value(c, "elisa_abeta42_guhcl", "abeta42_guhcl", d)
    ab2, ab2s = elisa_value(c, "elisa_abeta42_guhcl_plate2", "abeta42_guhcl_p2", d)
    pt, _ = elisa_value(c, "elisa_ptau_ripa", "ptau_ripa", d)
    pt2, _ = elisa_value(c, "elisa_ptau_ripa_plate2", "ptau_ripa_p2", d)
    nums = [v for v in [*neun.values(), ab, pt] if v is not None]
    return {"basis": "lab_record", "numbers": nums, "alt_numbers": {"abeta42 repeat": ab2, "ptau repeat": pt2},
            "answer": "NeuN+ per mm^2 " + ", ".join(f"{k} {rnd(v)}" for k, v in neun.items())
                      + f"; Abeta42 {rnd(ab) if ab is not None else abs_} pg/ug (repeat plate: "
                      f"{rnd(ab2) if ab2 is not None else ab2s}); pTau {rnd(pt)} pg/ug (repeat plate: {rnd(pt2)})"}


def t_plates(c, q, s):
    es = [e for e in c.runs if e.startswith("elisa_")]
    return {"basis": "lab_contents", "numbers": [len(es)], "categorical": ["Abeta42", "pTau"],
            "answer": f"{len(es)} plates: Abeta42 (GuHCl) x2 (May and August repeat), pTau (RIPA) x2 (May and August repeat)"}


TRUTH = {"neun": t_neun, "sheet": t_sheet, "elisa": t_elisa, "artifact": t_artifact, "elisa_stat": t_elisa_stat,
         "flow": t_flow, "group": t_group, "within_donor": t_within_donor, "extreme": t_extreme,
         "conflicting_extreme": t_conflicting_extreme, "spearman": t_spearman, "mean": t_mean, "range": t_range,
         "layer_avg": t_layer_avg, "count": t_count, "tested": t_tested, "not_in_lab": t_not_in_lab,
         "conflict": t_conflict, "list_conflicts": t_list_conflicts, "donor_summary": t_donor_summary,
         "plates": t_plates}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "questions.jsonl"))
    ap.add_argument("--out", default=str(L.PRIVATE / "truth.jsonl"))
    args = ap.parse_args()
    L.check_sources()
    c = Ctx()
    qs = [json.loads(x) for x in Path(args.questions).read_text().splitlines() if x.strip()]
    out = []
    for q in qs:
        t = TRUTH[q["spec"]["fn"]](c, q, q["spec"])
        t = {"id": q["id"], "kind": q["kind"], "question": q["question"], "answer_type": q["answer_type"],
             "tolerance": q.get("tolerance"), "conflicts": q.get("conflicts", []), **t}
        t["numbers"] = [None if v is None else float(v) for v in t.get("numbers", [])]
        out.append(t)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("".join(json.dumps(t, default=float) + "\n" for t in out))
    kinds = {}
    for t in out:
        kinds[t["kind"]] = kinds.get(t["kind"], 0) + 1
    print(f"{len(out)} questions -> {args.out}: {kinds}")


if __name__ == "__main__":
    main()
