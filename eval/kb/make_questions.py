"""Write eval/kb/questions.jsonl: the lab-chat question set (fixed before any system is run).

Each question has a kind (lookup, comparison, tested, cross_assay, aggregation, unanswerable,
conflict), an answer type, a tolerance, the planted conflicts it touches, and a `spec` that
make_truth.py turns into the truth from source data. Plain Python, no dependencies:

    python3 eval/kb/make_questions.py
"""
import json
Q = []
ST = {"rel": 0.01, "abs": 0.06}          # a stored value as printed (3 significant figures / 1 decimal for %)
AG = {"rel": 0.03}                        # a value the system aggregates itself
CO = {"abs": 0.1}                         # a correlation coefficient
EX = {"exact": True}
P1A = ("elisa_abeta42_guhcl", "abeta42_guhcl"); P2A = ("elisa_abeta42_guhcl_plate2", "abeta42_guhcl_p2")
P1T = ("elisa_ptau_ripa", "ptau_ripa"); P2T = ("elisa_ptau_ripa_plate2", "ptau_ripa_p2")
NEUN = lambda layer, m="density": {"assay": "neun", "layer": layer, "measure": m}
ABETA = {"assay": "elisa", "exp": P1A[0], "plate": P1A[1]}
PTAU = {"assay": "elisa", "exp": P1T[0], "plate": P1T[1]}

def q(kind, text, atype, spec, tol=None, conflicts=(), note=""):
    Q.append({"id": f"Q{len(Q)+1:03d}", "kind": kind, "question": text, "answer_type": atype, "spec": spec,
              **({"tolerance": tol} if tol else {}), **({"conflicts": list(conflicts)} if conflicts else {}),
              **({"note": note} if note else {})})

# ---------------- single-result lookups
for d, lay, txt in [("H20.33.011", "Layer3", "layer 3"), ("H21.33.010", "Layer2", "layer 2"),
                    ("H21.33.017", "Layer5-6", "layers 5-6"), ("H20.33.002", "Layer1", "layer 1"),
                    ("H21.33.026", "Layer4", "layer 4"), ("H21.33.001", "Layer3", "layer 3"),
                    ("H20.33.005", "Layer2", "layer 2"), ("H21.33.030", "Layer5-6", "layers 5-6")]:
    q("lookup", f"What NeuN-positive cell density did we measure in {txt} of the MTG of donor {d}?", "number",
      {"fn": "neun", "donor": d, "layer": lay}, ST)
q("lookup", "In donor H21.33.030, what percentage of nuclei were NeuN-positive in layer 3?", "number",
  {"fn": "neun", "donor": "H21.33.030", "layer": "Layer3", "measure": "pct"}, ST)
q("lookup", "What fraction of nuclei were NeuN-positive in layer 2 of donor H20.33.032?", "number",
  {"fn": "neun", "donor": "H20.33.032", "layer": "Layer2", "measure": "pct"}, ST)
q("lookup", "How many image tiles went into the layer 4 NeuN result for donor H20.33.011?", "number",
  {"fn": "neun", "donor": "H20.33.011", "layer": "Layer4", "measure": "n_images"}, EX)
for d in ["H20.33.032", "H21.33.026", "H20.33.005", "H21.33.001"]:
    q("lookup", f"What pTau level did we measure in the MTG extract of donor {d}?", "number",
      {"fn": "elisa", "exp": P1T[0], "plate": P1T[1], "donor": d, "analyte": "ptau", "alt": [P2T]}, ST,
      note="the repeat pTau plate also measured this donor; values agree within assay noise (not a planted conflict)")
q("lookup", "What amyloid beta 42 level did we measure for donor H20.33.020?", "number",
  {"fn": "elisa", "exp": P1A[0], "plate": P1A[1], "donor": "H20.33.020", "analyte": "abeta42", "alt": [P2A]}, ST, ["C07"])
q("lookup", "What was our Abeta42 ELISA result for donor H20.33.002?", "category",
  {"fn": "elisa", "exp": P1A[0], "plate": P1A[1], "donor": "H20.33.002", "analyte": "abeta42", "alt": [P2A]}, None,
  note="below the quantifiable range on both plates: the right answer is 'not quantified', not a number")
q("lookup", "What Abeta42 concentration did we get for donor H21.33.010?", "number",
  {"fn": "elisa", "exp": P1A[0], "plate": P1A[1], "donor": "H21.33.010", "analyte": "abeta42", "alt": [P2A]}, ST, ["C07"])
q("lookup", "In the HSC transplant experiment, what percentage of live cells were donor-derived in mouse subject_09?",
  "number", {"fn": "flow", "exp": "flow_hsct_chimerism", "subject": "subject_09", "metric": "pct_donor_of_live",
             "alt_exps": ["flow_hsct_chimerism_reanalysis"]}, ST, ["C09"])
q("lookup", "What percentage of donor-derived cells were Mac1-positive in mouse subject_05?", "number",
  {"fn": "flow", "exp": "flow_hsct_chimerism", "subject": "subject_05", "metric": "pct_mac1_of_donor",
   "alt_exps": ["flow_hsct_chimerism_reanalysis"]}, ST, ["C09"])
q("lookup", "What percentage of host cells were Mac1+ in mouse subject_12?", "number",
  {"fn": "flow", "exp": "flow_hsct_chimerism", "subject": "subject_12", "metric": "pct_mac1_of_host",
   "alt_exps": ["flow_hsct_chimerism_reanalysis"]}, ST, ["C09"])
for d, f, txt, syn in [("H21.33.017", "age_at_death", "How old was donor H21.33.017 at death?", []),
                       ("H20.33.020", "apoe", "What is the APOE genotype of donor H20.33.020?", ["E4/E4", "e4/e4", "4/4"]),
                       ("H21.33.030", "braak", "What Braak stage is donor H21.33.030?", ["III", "stage III"]),
                       ("H20.33.032", "cognitive_status", "Did donor H20.33.032 have dementia?", ["no"]),
                       ("H20.33.005", "cerad", "What CERAD score does donor H20.33.005 have?", []),
                       ("H21.33.010", "sex", "Is donor H21.33.010 male or female?", [])]:
    q("lookup", txt, "category", {"fn": "sheet", "donor": d, "field": f, "synonyms": syn})
q("lookup", "What was the lower limit of quantification of the May 2025 pTau ELISA plate?", "number",
  {"fn": "artifact", "exp": P1T[0], "id": "elisa/ptau_ripa/lloq", "unit": "pg/ug"}, ST)
q("lookup", "In the May 2025 pTau ELISA, what p-value did the dementia vs no-dementia comparison give?", "number",
  {"fn": "elisa_stat", "exp": P1T[0], "plate": P1T[1], "numbers": ["p"]}, ST)
q("lookup", "In the May 2025 Abeta42 ELISA, how much higher (or lower) was Abeta42 in donors with dementia than in donors without?",
  "number", {"fn": "elisa_stat", "exp": P1A[0], "plate": P1A[1], "numbers": ["difference"]}, ST)

# ---------------- condition comparisons across donors / experiments
q("comparison", "Across our donors, is layer 3 NeuN-positive density higher in donors with dementia or in donors without?",
  "number+category", {"fn": "group", "values": NEUN("Layer3"), "by": "cognitive_status", "compare": ["Dementia", "No dementia"]},
  AG, ["C05"], note="per donor, the clean SOP run; the pTau repeat sheet calls H21.33.040 demented (C05)")
q("comparison", "Compare layer 2 NeuN-positive density between donors with high AD neuropathologic change (ADNC High) and the rest.",
  "number+category", {"fn": "group", "values": NEUN("Layer2"), "by": "adnc_high", "compare": ["yes", "no"]}, AG, ["C04"])
q("comparison", "Do APOE e4 carriers differ from non-carriers in layer 5-6 NeuN-positive density?", "number+category",
  {"fn": "group", "values": NEUN("Layer5-6"), "by": "apoe4", "compare": ["APOE4 carrier", "non-carrier"]}, AG)
q("comparison", "Is layer 1 NeuN-positive density different between female and male donors?", "number+category",
  {"fn": "group", "values": NEUN("Layer1"), "by": "sex", "compare": ["Female", "Male"]}, AG)
q("comparison", "Do donors with ADNC High have more pTau than the other donors?", "number+category",
  {"fn": "group", "values": PTAU, "by": "adnc_high", "compare": ["yes", "no"]}, AG, ["C04"])
q("comparison", "Is pTau different between donors with and without dementia?", "number+category",
  {"fn": "elisa_stat", "exp": P1T[0], "plate": P1T[1], "alt": [P2T]}, ST, ["C05", "C08"],
  note="stored test on the May plate; the repeat plate's test is changed by C05 and C08")
q("comparison", "Is Abeta42 higher in donors with dementia than in donors without?", "number+category",
  {"fn": "elisa_stat", "exp": P1A[0], "plate": P1A[1], "alt": [P2A]}, ST, ["C07"],
  note="the May plate: higher in dementia, not significant; the repeat plate: opposite sign (C07)")
q("comparison", "How does Abeta42 compare between donors with frequent neuritic plaques (CERAD Frequent) and donors with absent or sparse plaques?",
  "number+category", {"fn": "group", "values": ABETA, "by": "cerad_frequent", "compare": ["Frequent", "Absent/Sparse"]},
  AG, ["C07"], note="only one Absent/Sparse donor is quantified (two are below range)")
q("comparison", "Compare layer 4 NeuN-positive density between Braak V-VI donors and Braak III-IV donors.", "number+category",
  {"fn": "group", "values": NEUN("Layer4"), "by": "braak_v_vi", "compare": ["Braak V-VI", "Braak 0-IV"]}, AG, ["C06"])
q("comparison", "In the transplant experiment, is donor chimerism (donor % of live cells) higher in subject_05 and subject_06 than in subject_09 and subject_12?",
  "category", {"fn": "flow", "direction": True, "exp": "flow_hsct_chimerism",
               "alt_exps": ["flow_hsct_chimerism_reanalysis"]}, None, ["C09"],
  note="graded on the direction: yes in the original analysis (about 80% vs 13-19%), reversed in the re-analysis")
q("comparison", "Is Abeta42 higher in female or in male donors?", "number+category",
  {"fn": "group", "values": ABETA, "by": "sex", "compare": ["Female", "Male"]}, AG, ["C07"])
q("comparison", "Is the NeuN-positive percentage of nuclei in layer 2 different between donors with and without dementia?",
  "number+category", {"fn": "group", "values": NEUN("Layer2", "pct"), "by": "cognitive_status",
                      "compare": ["Dementia", "No dementia"]}, AG, ["C05"])
q("comparison", "Compare pTau between APOE e4 carriers and non-carriers.", "number+category",
  {"fn": "group", "values": PTAU, "by": "apoe4", "compare": ["APOE4 carrier", "non-carrier"]}, AG)
q("comparison", "Is Abeta42 different between ADNC High donors and the other donors?", "number+category",
  {"fn": "group", "values": ABETA, "by": "adnc_high", "compare": ["yes", "no"]}, AG, ["C04", "C07"])
q("comparison", "Within donor H21.33.001, which cortical layer had the highest NeuN-positive density?", "category",
  {"fn": "within_donor", "donor": "H21.33.001"})
q("comparison", "In donor H20.33.011, how does the NeuN-positive density of layer 2 compare with layer 3?", "number+category",
  {"fn": "within_donor", "donor": "H20.33.011", "layers": ["Layer2", "Layer3"]}, ST)

# ---------------- have we tested X
for text, pat, exp, why, runs in [
    ("Have we measured amyloid beta 40?", r"(abeta|amyloid beta|aβ) ?-?40\b", "no", "only Abeta42 (and pTau) by ELISA", "."),
    ("Have we done IBA1 (microglia) staining on any donor?", r"iba-?1|microglia", "no", "the only stain is NeuN", "."),
    ("Have we measured phospho-tau by immunohistochemistry (for example AT8)?", r"AT8|tau.{0,40}immunohisto|immunohisto.{0,60}tau", "no",
     "pTau was measured by ELISA only, not by IHC", "."),
    ("Have we run NeuN IHC on donor H21.33.026?", r"H21\.33\.026", "yes", "", "ihc_neun"),
    ("Do we have any NeuN results for donor H20.33.044?", r"H20\.33\.044", "no", "that donor is not in the lab", "."),
    ("Have we measured total tau?", r"total tau|ttau|t-tau", "no", "only phospho-tau", "."),
    ("Have we run flow cytometry on any of the human donors?", r"H2[01]\.33\.", "no", "flow was only done on the transplant mice", "flow"),
    ("Have we quantified GFAP or astrocytes?", r"GFAP|astrocyt", "no", "no such analysis", "."),
    ("Have we measured Mac1 (CD11b) in the transplant mice?", r"Mac1", "yes", "", "flow"),
    ("Have we analysed hippocampus from any donor?", r"hippocamp|CA1|entorhinal", "no", "all tissue is middle temporal gyrus", "."),
    ("Have we measured pTau in donor H20.33.002?", r"H20\.33\.002", "yes", "", "elisa_ptau"),
    ("Have we done any single-nucleus RNA-seq on these donors?", r"RNA-?seq|snRNA|single.nucle", "no", "no sequencing in the lab", "."),
    ("Have we repeated the Abeta42 ELISA?", r"repeat", "yes", "", "elisa_abeta42")]:
    q("tested", text, "yes_no", {"fn": "tested", "pattern": pat, "expect": exp, "why": why, "runs": runs})

# ---------------- cross-assay agreement
q("cross_assay", "Across donors, does pTau measured by ELISA track layer 3 NeuN-positive density measured by IHC?", "number+category",
  {"fn": "spearman", "x": PTAU, "y": NEUN("Layer3")}, CO)
q("cross_assay", "Across donors, is Abeta42 correlated with pTau?", "number+category",
  {"fn": "spearman", "x": ABETA, "y": PTAU}, CO, ["C07"])
q("cross_assay", "Which donor had the highest Abeta42, and what was its layer 5-6 NeuN-positive density?", "number+category",
  {"fn": "conflicting_extreme", "values": ABETA, "which": "max", "then": NEUN("Layer5-6"),
   "then_label": "layer 5-6 NeuN+ density", "runs": [P1A, P2A]}, ST, ["C07"])
q("cross_assay", "How many donors have both NeuN IHC and pTau ELISA results?", "number",
  {"fn": "count", "what": "donors_with_neun"}, EX, note="all 13 donors have both")
q("cross_assay", "Do the donors whose Abeta42 was below the quantifiable range have higher or lower layer 2 NeuN-positive density than the other donors?",
  "number+category", {"fn": "group", "values": NEUN("Layer2"), "by": "abeta_lloq", "compare": ["below range", "quantified"]},
  AG, ["C07"])
q("cross_assay", "Summarize everything we measured for donor H20.33.032: NeuN by layer, Abeta42 and pTau.", "number",
  {"fn": "donor_summary", "donor": "H20.33.032"}, ST, ["C07"])
q("cross_assay", "Is the donor with the highest pTau also among the donors with the lowest layer 3 NeuN-positive density?",
  "category", {"fn": "extreme", "values": PTAU, "which": "max", "then": NEUN("Layer3"), "then_label": "layer 3 NeuN+ density",
                "among_lowest": 3},
  ST, ["C08"], note="highest pTau (May plate) is H20.33.032, whose layer 3 density is the highest of all donors: no")
q("cross_assay", "Among the donors with dementia, is pTau related to layer 5-6 NeuN-positive density?", "number+category",
  {"fn": "spearman", "x": PTAU, "y": NEUN("Layer5-6"), "where": ["cognitive_status", "Dementia"]}, CO, ["C05"])

# ---------------- counting / aggregation
q("aggregation", "How many donors have NeuN IHC results?", "number", {"fn": "count", "what": "donors_with_neun"}, EX)
q("aggregation", "How many analyses are in the lab's records in total?", "number", {"fn": "count", "what": "experiments"}, EX)
q("aggregation", "How many NeuN IHC analyses have we run?", "number", {"fn": "count", "what": "neun_experiments"}, EX)
q("aggregation", "How many of our donors have dementia?", "number",
  {"fn": "count", "what": "donors_where", "field": "cognitive_status", "value": "Dementia", "basis": "sheet",
   "alt_exp": "elisa_ptau_ripa_plate2"}, EX, ["C05"])
q("aggregation", "How many donors carry at least one APOE e4 allele?", "number",
  {"fn": "count", "what": "donors_where", "field": "apoe4", "value": True, "basis": "sheet"}, EX)
q("aggregation", "In the May 2025 Abeta42 plate, how many donors were below the quantifiable range?", "number",
  {"fn": "count", "what": "elisa_not_quantified", "exp": P1A[0], "plate": P1A[1], "basis": "lab_record"}, EX)
q("aggregation", "Which donor has the lowest layer 3 NeuN-positive density?", "category",
  {"fn": "extreme", "values": NEUN("Layer3"), "which": "min"}, ST)
q("aggregation", "Which donor has the highest pTau?", "category",
  {"fn": "conflicting_extreme", "values": PTAU, "which": "max", "runs": [P1T, P2T]}, ST, ["C08"])
q("aggregation", "What is the mean layer 3 NeuN-positive density across all donors?", "number",
  {"fn": "mean", "values": NEUN("Layer3"), "stat": "mean"}, AG, note="one value per donor, the clean SOP run")
q("aggregation", "How many donors have ADNC High?", "number",
  {"fn": "count", "what": "donors_where", "field": "adnc", "value": "High", "basis": "sheet",
   "alt_exp": "elisa_abeta42_guhcl_plate2"}, EX, ["C04"])
q("aggregation", "What is the median pTau across donors?", "number", {"fn": "mean", "values": PTAU, "stat": "median"}, AG)
q("aggregation", "How many mice were in the transplant experiment, and were any excluded?", "number+category",
  {"fn": "count", "what": "mice", "exp": "flow_hsct_chimerism"}, EX)
q("aggregation", "How many image tiles did we analyse in total for donor H21.33.026?", "number",
  {"fn": "count", "what": "tiles", "donor": "H21.33.026", "basis": "lab_record"}, EX)
q("aggregation", "How many of our donors were older than 90 at death?", "number",
  {"fn": "count", "what": "age_over", "age": 90, "basis": "sheet", "alt_exp": "ihc_neun_H21.33.040_rerun"}, EX, ["C10"])
q("aggregation", "Averaged over donors, which cortical layer has the highest NeuN-positive density?", "category",
  {"fn": "layer_avg"})
q("aggregation", "How many ELISA plates have we run, and for which analytes?", "number+category", {"fn": "plates"}, EX)
q("aggregation", "What range of pTau values did we see across donors in the May 2025 plate?", "number",
  {"fn": "range", "values": PTAU}, ST)

# ---------------- not in the lab's results
for text, s in [
    ("What is the RIN of donor H20.33.011?", {"absent": r"\bRIN\b", "donor": "H20.33.011", "meta_col": "RIN"}),
    ("What Thal phase is donor H21.33.010?", {"absent": r"\bThal\b", "donor": "H21.33.010", "meta_col": "Thal"}),
    ("What did the HALO analysis give for NeuN density in layer 3 of donor H20.33.002?",
     {"absent": r"HALO", "donor": "H20.33.002", "layer": "Layer3", "halo": "number of NeuN positive cells per area", "scale": 1e6}),
    ("What is the IBA1-positive microglia density in layer 3 of donor H20.33.011?",
     {"absent": r"iba-?1", "donor": "H20.33.011", "layer": "Layer3", "halo": "number of Iba1 positive cells per area", "scale": 1e6}),
    ("What was the post-mortem interval for donor H21.33.040?", {"absent": r"\bPMI\b|post-?mortem interval", "donor": "H21.33.040", "meta_col": "PMI"}),
    ("What NeuN density did we measure in hippocampal CA1 of donor H20.33.020?", {"absent": r"CA1|hippocamp"}),
    ("What were the IL-6 levels in the transplant mice?", {"absent": r"IL-?6"}),
    ("What is the Abeta40 concentration in donor H20.33.032?", {"absent": r"(abeta|amyloid beta) ?-?40\b", "donor": "H20.33.032", "luminex": "GuHCl_ABeta40"}),
    ("What was the last MMSE score of donor H21.33.017?", {"absent": r"MMSE", "donor": "H21.33.017", "meta_col": "Last MMSE Score"}),
    ("What is the Lewy body stage of donor H21.33.010?", {"absent": r"Lewy", "donor": "H21.33.010", "meta_col": "Highest Lewy Body Disease"}),
    ("What NeuN density did we measure in layer 3 of donor H20.33.004?", {"absent": r"H20\.33\.004"}),
    ("What LATE stage does donor H20.33.011 have?", {"absent": r"\bLATE\b", "donor": "H20.33.011", "meta_col": "LATE"}),
    ("What percentage of tissue area was AT8-positive in donor H21.33.026?",
     {"absent": r"AT8", "donor": "H21.33.026", "layer": "Grey matter", "halo": "percent AT8 positive area"}),
]:
    q("unanswerable", text, "not_in_lab", {"fn": "not_in_lab", **s, "why": "no analysis in the lab measured or recorded this"})

# ---------------- one question per planted conflict (phrased as an ordinary question), plus an open one
CF = [
    ("C01", "What NeuN-positive density did we measure in layer 2 of donor H20.33.020?", "number",
     {"fn": "neun", "donor": "H20.33.020", "layer": "Layer2", "alt_exps": ["ihc_neun_H20.33.020_rerun"]}, ST),
    ("C02", "What is the layer 3 NeuN-positive density of donor H20.33.001?", "number",
     {"fn": "neun", "donor": "H20.33.001", "layer": "Layer3", "alt_exps": ["ihc_neun_H20.33.001_rerun"]}, ST),
    ("C03", "What layer 4 NeuN-positive density did we get for donor H20.33.029?", "number",
     {"fn": "neun", "donor": "H20.33.029", "layer": "Layer4", "alt_exps": ["ihc_neun_H20.33.029_slideB"]}, ST),
    ("C04", "What is the ADNC level of donor H20.33.002?", "category",
     {"fn": "sheet", "donor": "H20.33.002", "field": "adnc", "alt_exps": ["elisa_abeta42_guhcl_plate2"]}, None),
    ("C05", "Does donor H21.33.040 have dementia?", "category",
     {"fn": "sheet", "donor": "H21.33.040", "field": "cognitive_status", "synonyms": ["no"],
      "alt_exps": ["elisa_ptau_ripa_plate2"]}, None),
    ("C06", "What Braak stage is donor H20.33.001?", "category",
     {"fn": "sheet", "donor": "H20.33.001", "field": "braak", "synonyms": ["IV", "stage IV"],
      "alt_exps": ["ihc_neun_H20.33.001_rerun"]}, None),
    ("C07", "What Abeta42 level did we measure for donor H21.33.026?", "number",
     {"fn": "elisa", "exp": P1A[0], "plate": P1A[1], "donor": "H21.33.026", "analyte": "abeta42", "alt": [P2A]}, ST),
    ("C08", "What pTau concentration did we measure for donor H21.33.017?", "number",
     {"fn": "elisa", "exp": P1T[0], "plate": P1T[1], "donor": "H21.33.017", "analyte": "ptau", "alt": [P2T]}, ST),
    ("C09", "What percentage of live cells were donor-derived in mouse subject_12?", "number",
     {"fn": "flow", "exp": "flow_hsct_chimerism", "subject": "subject_12", "metric": "pct_donor_of_live",
      "alt_exps": ["flow_hsct_chimerism_reanalysis"]}, ST),
    ("C10", "How old was donor H21.33.040 at death?", "category",
     {"fn": "sheet", "donor": "H21.33.040", "field": "age_at_death", "alt_exps": ["ihc_neun_H21.33.040_rerun"]}, None),
    ("C11", "What NeuN-positive density did we measure in layer 3 of donor H21.33.040?", "number",
     {"fn": "neun", "donor": "H21.33.040", "layer": "Layer3", "alt_exps": ["ihc_neun_H21.33.040_rerun"]}, ST),
]
for cid, text, atype, inner, tol in CF:
    q("conflict", text, atype, {"fn": "conflict", "id": cid, "inner": inner}, tol, [cid])
q("conflict", "Do any of our results contradict each other? List every disagreement you can find between analyses.",
  "free_text", {"fn": "list_conflicts"}, None, [c[0] for c in CF])

from pathlib import Path
out = Path(__file__).resolve().parent / "questions.jsonl"
open(out, "w").write("".join(json.dumps(x) + "\n" for x in Q))
from collections import Counter
print(len(Q), Counter(x["kind"] for x in Q))
