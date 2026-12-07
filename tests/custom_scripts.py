"""The scripted model's custom step for the Seahorse XF Mito Stress Test (synth_seahorse.py), shared by the tests
(test_custom_step.py) and the demo server (desktop/dev/demo_server.py). No built-in tool reads Seahorse data."""

import json
import re

from benchanalyst.synth_seahorse import BACKGROUND, FILE, GROUPS, ROWS

PURPOSE = ("Agilent's Mito Stress Test parameters per well and per group from the Wave rate table (no built-in tool "
           "reads Seahorse XF data): non-mitochondrial OCR (min after rotenone/antimycin A), basal (last baseline - "
           "non-mito), ATP-linked (last baseline - min after oligomycin), proton leak (min after oligomycin - "
           "non-mito), maximal (max after FCCP - non-mito), spare capacity (maximal - basal; and maximal / basal x "
           "100); wells that do not respond to FCCP are flagged and left out of the group means.")

MITO_CODE = '''# Mito Stress Test parameters (Agilent's definitions) per well, from the Wave rate table
df = read_table("seahorse_mito_stress.csv")
df = df[df["Group"] != "Background"]            # no-cell wells are background, not samples

def phase(w, first, last):
    return w.loc[w["Measurement"].between(first, last), "OCR"]

rows = []
for well, w in df.groupby("Well"):
    last_base = phase(w, 3, 3).iloc[0]          # the last rate before oligomycin
    oligo_min = phase(w, 4, 6).min()
    fccp_max = phase(w, 7, 9).max()
    non_mito = phase(w, 10, 12).min()           # after rotenone/antimycin A
    basal = last_base - non_mito
    maximal = fccp_max - non_mito
    rows.append({"well": well, "group": w["Group"].iloc[0], "non_mito": non_mito, "basal": basal,
                 "atp_linked": last_base - oligo_min, "proton_leak": oligo_min - non_mito,
                 "maximal": maximal, "spare_capacity": maximal - basal,
                 "spare_capacity_pct": 100 * maximal / basal,
                 "qc": "" if fccp_max > 1.1 * last_base else "no FCCP response"})
per_well = pd.DataFrame(rows)
params = ["non_mito", "basal", "atp_linked", "proton_leak", "maximal", "spare_capacity", "spare_capacity_pct"]
for p in params:
    results[p] = dict(zip(per_well["well"], per_well[p].round(3)))
    units[p] = "%" if p.endswith("pct") else "pmol/min"
kept = per_well[per_well["qc"] == ""]
means = kept.groupby("group")[params].mean().round(3)
for p in params:
    results["mean_" + p] = means[p].to_dict()
    units["mean_" + p] = units[p]
flagged = per_well[per_well["qc"] != ""]
results["per_well"] = per_well.round(3)
results["group_means"] = means.reset_index()
results["n_flagged"] = len(flagged)
results["flagged"] = "; ".join(f"{r.well} ({r.group}): {r.qc}" for r in flagged.itertuples()) or "none"

# the traces with the injections, and spare capacity per well
times = df.groupby("Measurement")["Time"].mean()
colors = {"Vehicle": "#0072B2", "Metformin": "#E69F00", "BAM15": "#009E73"}
fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6), gridspec_kw={"width_ratios": [1.7, 1]})
for well, w in df.groupby("Well"):
    bad = well in set(flagged["well"])
    a1.plot(w["Time"], w["OCR"], color="#D55E00" if bad else colors.get(w["Group"].iloc[0], "grey"),
            lw=2 if bad else 0.8, ls="--" if bad else "-", alpha=1 if bad else 0.6,
            label=f"{well}: {per_well.set_index('well').loc[well, 'qc']}" if bad else None)
for m, name in ((3, "Oligomycin"), (6, "FCCP"), (9, "Rot/AA")):
    x = (times[m] + times[m + 1]) / 2
    a1.axvline(x, color="#888888", lw=0.7)
    a1.annotate(name, (x, 1), xycoords=("data", "axes fraction"), fontsize=7, ha="left", va="top",
                xytext=(2, -2), textcoords="offset points")
for g, c in colors.items():
    a1.plot([], [], color=c, label=g)
a1.set_xlabel("Time (min)")
a1.set_ylabel("OCR (pmol/min)")
a1.legend(fontsize=7, frameon=False, loc="upper right")
for i, g in enumerate(colors):
    sub = per_well[per_well["group"] == g]
    ok = sub[sub["qc"] == ""]
    a2.scatter([i] * len(ok), ok["spare_capacity"], color=colors[g], s=18, zorder=3)
    bad = sub[sub["qc"] != ""]
    a2.scatter([i] * len(bad), bad["spare_capacity"], color="#D55E00", marker="x", s=40, zorder=4)
    for r in bad.itertuples():
        a2.annotate(r.well, (i, r.spare_capacity), fontsize=7, xytext=(5, 0), textcoords="offset points")
    a2.hlines(ok["spare_capacity"].mean(), i - 0.25, i + 0.25, color="black", lw=1)
a2.axhline(0, color="#888888", lw=0.6)
a2.set_xticks(range(len(colors)), list(colors))
a2.set_ylabel("Spare capacity (pmol/min)")
fig.tight_layout()
results["traces"] = fig
'''

# the first version without the quality flag (the scientist asks for it in the Revise test)
MITO_CODE_NO_QC = MITO_CODE.replace('"" if fccp_max > 1.1 * last_base else "no FCCP response"', '""')


def conditions():
    return {f"{ROWS[g]}{c:02d}": {"group": g} for g in GROUPS for c in range(2, 8)}


def _last(messages):
    try:
        return json.loads(messages[-1]["content"])
    except (json.JSONDecodeError, KeyError, TypeError):
        return {}


def _flagged_wells(messages):
    """The wells the custom step flagged, read from its result (as a model reads it)."""
    for m in reversed(messages):
        if m.get("role") == "tool" and "custom/mito_stress/flagged" in str(m.get("content")):
            res = _last([m])
            for t in res.get("texts") or []:
                if t.get("id") == "custom/mito_stress/flagged":
                    return re.findall(r"\b([A-H]\d\d) \(", t.get("value") or "")
    return []


REPORT = ("## Mito Stress Test\n\nNo built-in tool reads Seahorse XF exports, so the parameters were computed by a custom "
          "step (not validated) from the Wave rate table, with Agilent's definitions.\n\n"
          "| Group | Basal | ATP-linked | Proton leak | Maximal | Spare capacity | Spare (% of basal) |\n"
          "| --- | --- | --- | --- | --- | --- | --- |\n"
          + "".join(f"| {g} | [[custom/mito_stress/mean_basal/{g}]] | [[custom/mito_stress/mean_atp_linked/{g}]] | "
                    f"[[custom/mito_stress/mean_proton_leak/{g}]] | [[custom/mito_stress/mean_maximal/{g}]] | "
                    f"[[custom/mito_stress/mean_spare_capacity/{g}]] | [[custom/mito_stress/mean_spare_capacity_pct/{g}]] |\n"
                    for g in GROUPS)
          + "\nNon-mitochondrial OCR was [[custom/mito_stress/mean_non_mito/Vehicle]] in vehicle wells.\n\n"
          "## Quality\n\nFlagged wells: [[custom/mito_stress/flagged]]. They are left out of the group means and the "
          "test (excluded).\n\n## Spare capacity between groups\n\n[[stats/spare_capacity/test]]: p = "
          "[[stats/spare_capacity/p]]. Wells are technical replicates of one cell preparation, so this compares wells "
          "of one plate, not independent experiments.\n")


def ack_open(messages):
    res = _last(messages)
    keys = [f["key"] for f in res.get("open_findings", [])]
    return [("acknowledge", {"items": [{"key": k, "handling": "values from the custom step are marked not validated "
                                                              "in the report; flagged wells are excluded"}
                                       for k in keys]})] if keys else [("list_artifacts", {"prefix": "custom/"})]


def after_review(messages, revised_code=MITO_CODE):
    """What a model does with the custom step's answer: stored -> record the groups; revise -> change the code and
    call again; reject -> finish without it."""
    res = _last(messages)
    if res.get("decision") == "revise":
        return [("custom_step", {"name": "mito_stress", "purpose": PURPOSE, "code": revised_code, "inputs": [FILE]})]
    if res.get("decision") == "reject":
        return [("finish", {"report": "The custom step for the Mito Stress Test parameters was rejected by the "
                                      "scientist, and no built-in tool reads Seahorse data: no values are reported."})]
    return [("record_conditions", {"conditions": conditions()})]


def mito_steps(first_code=MITO_CODE, revised_code=MITO_CODE):
    """The analysis as the scripted model runs it: read the sheet, the custom step (reviewed in ask mode), the groups,
    the flagged wells excluded, compare_groups on spare capacity, verify, acknowledge, finish."""
    def maybe_record(messages):
        res = _last(messages)
        if res.get("stored") and "decision" not in res and any(
                m.get("role") == "tool" and '"decision": "revise"' in str(m.get("content")) for m in messages):
            return [("record_conditions", {"conditions": conditions()})]
        return [("list_artifacts", {"prefix": "custom/mito_stress/mean_"})]

    def exclude(messages):
        wells = _flagged_wells(messages)
        if wells:
            return [("exclude_samples", {"samples": wells, "reason": "no FCCP response (flagged by the custom step)"})]
        return [("list_artifacts", {"prefix": "custom/mito_stress/n_flagged"})]
    return [
        [("read_file", {"name": "experiment.md"})],
        "No built-in tool reads Seahorse XF exports or computes Mito Stress Test parameters; I will compute them in a "
        "custom step from the Wave rate table and flag wells that did not respond to an injection.",
        [("custom_step", {"name": "mito_stress", "purpose": PURPOSE, "code": first_code, "inputs": [FILE]})],
        lambda m: after_review(m, revised_code),
        maybe_record,
        exclude,
        [("compare_groups", {"name": "spare_capacity", "value_id": "custom/mito_stress/spare_capacity/{sample}",
                             "group_field": "group", "design": "multi_group", "order": list(GROUPS)})],
        [("verify", {})],
        ack_open,
        [("finish", {"report": REPORT})],
    ]


def background_wells():
    return list(BACKGROUND)
