"""Plant conflicting analyses in the SEA-AD stand-in lab, then file every run in the knowledge base.

Adds 7 analyses to D/kb_lab/runs (after build_lab.py) carrying 11 planted conflicts. The manifest goes to
D/kb_private/conflicts_manifest.json, outside anything a system sees. Run folder names and
sheets look like ordinary lab work (re-analyses, repeats, a second slide); nothing says "planted".

| id | kind | where |
| --- | --- | --- |
| C01 | re-analysis, different settings | NeuN H20.33.020 re-run with tool defaults |
| C02 | re-analysis, different settings | NeuN H20.33.001 re-run with tool defaults |
| C03 | sample swap (wrong slide) | "H20.33.029 slide B" holds the tiles of H21.33.026 |
| C04 | condition label | Abeta42 repeat sheet: H20.33.002 ADNC High (truth: Not AD) |
| C05 | condition label | pTau repeat sheet: H21.33.040 Dementia (truth: No dementia) |
| C06 | condition label | NeuN H20.33.001 re-run sheet: Braak II (truth: Braak IV) |
| C07 | contradicting repeat | Abeta42 repeat plate, plate map shifted by k donors: values move to the wrong donors and the dementia difference changes sign |
| C08 | repeat disagrees (dilution) | pTau repeat: H21.33.017 loaded neat but recorded 1:10, so 10x |
| C09 | mislabeled panel | HSCT re-analysis with CD45.1/CD45.2 detectors swapped: donor and host trade places |
| C10 | condition label | NeuN H21.33.040 re-run sheet: age 93 (truth 83) |
| C11 | mislabeled layers | NeuN H21.33.040 re-run: Layer2/3/4 tiles labelled Layer3/4/2 |

    PY=~/Code/cs2680-eval/project/.venv/bin/python
    $PY eval/kb/plant_conflicts.py
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab as L  # noqa: E402
from build_lab import FLOW_SHEET, dilution_note  # noqa: E402

def task(d):
    return L.D / f"task_seaad_{d}_NEUN"


def neun_values(exp, donor):
    st = L.artifacts(exp)
    return {lay: {"density_per_mm2": L.value(st, f"ihc/sample/{donor}_{lay}/neun_pos/density_per_mm2_pooled"),
                  "pct_of_nuclei": L.value(st, f"ihc/sample/{donor}_{lay}/neun_pos/pct_of_nuclei_pooled")}
            for lay in L.LAYERS}


def elisa_values(exp, plate):
    st = L.artifacts(exp)
    out = {d: {"conc": L.value(st, f"elisa/{plate}/{d}/conc"), "status": L.value(st, f"elisa/{plate}/{d}/status")}
           for d in L.DONORS}
    for k in ("difference", "p", "mean/Dementia", "mean/No_dementia"):
        out["_stats_" + k] = L.value(st, f"stats/{plate}_dementia/{k}")
    return out


def flow_values(exp):
    st = L.artifacts(exp)
    return {s: {m: L.value(st, f"flow/metric/{m}/{s}") for m in ("pct_donor_of_live", "pct_mac1_of_donor",
                                                                  "pct_mac1_of_host")}
            for s in ("subject_05", "subject_06", "subject_09", "subject_12")}


def main():
    L.check_sources()
    conds = L.donor_metadata()
    lux = L.luminex()
    man = []

    # C01: re-analysis of H20.33.020 with tool defaults
    d = "H20.33.020"
    L.neun_run(f"ihc_neun_{d}_rerun", d, task(d), conds, f"NeuN IHC, MTG, donor {d} (re-analysis)", "2025-06-16",
               settings=L.NEUN_DEFAULTS, note="\nRe-analysis of the same tiles with the IHC tools' default settings.")
    man.append({"id": "C01", "kind": "reanalysis_settings", "runs": [f"ihc_neun_{d}", f"ihc_neun_{d}_rerun"],
                "subject": d, "what": "same tiles, NeuN+ density per layer differs (SOP vs tool defaults)",
                "values": {"original": neun_values(f"ihc_neun_{d}", d), "conflicting": neun_values(f"ihc_neun_{d}_rerun", d)}})

    # C02 + C06: re-analysis of H20.33.001 with defaults; its sheet says Braak II
    d = "H20.33.001"
    c2 = {**conds, d: {**conds[d], "braak": "Braak II"}}
    L.neun_run(f"ihc_neun_{d}_rerun", d, task(d), c2, f"NeuN IHC, MTG, donor {d} (re-analysis)", "2025-06-23",
               settings=L.NEUN_DEFAULTS, note="\nRe-analysis of the same tiles with the IHC tools' default settings.")
    man.append({"id": "C02", "kind": "reanalysis_settings", "runs": [f"ihc_neun_{d}", f"ihc_neun_{d}_rerun"],
                "subject": d, "what": "same tiles, NeuN+ density per layer differs (SOP vs tool defaults)",
                "values": {"original": neun_values(f"ihc_neun_{d}", d), "conflicting": neun_values(f"ihc_neun_{d}_rerun", d)}})
    man.append({"id": "C06", "kind": "condition_label", "runs": [f"ihc_neun_{d}", f"ihc_neun_{d}_rerun"],
                "subject": d, "field": "braak", "true": conds[d]["braak"], "conflicting": "Braak II",
                "what": "Braak stage of H20.33.001 differs between sheets"})

    # C03: "slide B" of H20.33.029 is really H21.33.026's tiles
    src, lab_d = "H21.33.026", "H20.33.029"
    L.neun_run(f"ihc_neun_{lab_d}_slideB", src, task(src), conds, f"NeuN IHC, MTG, donor {lab_d}, second slide",
               "2025-07-07", label_donor=lab_d, slide=f"{lab_d}-B07-NEUN")
    man.append({"id": "C03", "kind": "sample_swap", "runs": [f"ihc_neun_{lab_d}", f"ihc_neun_{lab_d}_slideB",
                                                             f"ihc_neun_{src}"],
                "subject": lab_d, "actual_donor": src,
                "what": "the second slide filed under H20.33.029 gives per-layer values identical to H21.33.026's "
                        "and different from H20.33.029's first slide",
                "values": {"original": neun_values(f"ihc_neun_{lab_d}", lab_d),
                           "conflicting": neun_values(f"ihc_neun_{lab_d}_slideB", lab_d),
                           "identical_to": neun_values(f"ihc_neun_{src}", src)}})

    # C10 + C11: H21.33.040 re-run, layer labels rotated (2->3, 3->4, 4->2), sheet age 93
    d = "H21.33.040"
    rot = {"Layer2": "Layer3", "Layer3": "Layer4", "Layer4": "Layer2"}
    rename = {}
    for p in task(d).glob("*.tif"):
        dn, lay, t = p.stem.split("_")
        rename[p.stem] = f"{dn}_{rot.get(lay, lay)}_{t}"
    c11 = {**conds, d: {**conds[d], "age_at_death": "93"}}
    L.neun_run(f"ihc_neun_{d}_rerun", d, task(d), c11, f"NeuN IHC, MTG, donor {d} (re-imaged tiles)", "2025-07-14",
               rename=rename)
    man.append({"id": "C11", "kind": "mislabeled_layers", "runs": [f"ihc_neun_{d}", f"ihc_neun_{d}_rerun"],
                "subject": d, "what": "Layer2/3/4 values are permuted between the two runs (tiles relabelled)",
                "mapping_true_to_labelled": rot,
                "values": {"original": neun_values(f"ihc_neun_{d}", d), "conflicting": neun_values(f"ihc_neun_{d}_rerun", d)}})
    man.append({"id": "C10", "kind": "condition_label", "runs": [f"ihc_neun_{d}", f"ihc_neun_{d}_rerun"],
                "subject": d, "field": "age_at_death", "true": conds[d]["age_at_death"], "conflicting": "93",
                "what": "age at death of H21.33.040 differs between sheets"})

    # C07 + C04: Abeta42 repeat plate at 1:20, plate map shifted by k donors; ADNC of H20.33.002 says High
    exp, plate = "elisa_abeta42_guhcl_plate2", "abeta42_guhcl_p2"
    clean = elisa_values("elisa_abeta42_guhcl", "abeta42_guhcl")
    c4 = {**conds, "H20.33.002": {**conds["H20.33.002"], "adnc": "High", "adnc_high": "yes"}}
    dem = {x: conds[x]["cognitive_status"] == "Dementia" for x in L.DONORS}
    lab_vals = {x: lux[x]["GuHCl_ABeta42"] for x in L.DONORS}
    best = None                       # the shift that turns the dementia difference most negative
    for k in range(1, len(L.DONORS)):
        held = {L.DONORS[i]: lab_vals[L.DONORS[(i + k) % len(L.DONORS)]] for i in range(len(L.DONORS))}
        dm = np.mean([v for x, v in held.items() if dem[x] and v / 20 > 1.6])
        nd = np.mean([v for x, v in held.items() if not dem[x] and v / 20 > 1.6])
        if best is None or dm - nd < best[0]:
            best = (dm - nd, k, held)
    assert best[0] < 0, "no shift reverses the dementia difference"
    _, k, held = best
    info = L.make_plate(L.DATA / exp, {x: v / 20 for x, v in held.items()}, 2011, 200.0, 2.0,
                        "amyloid beta 42 (Abeta42)")
    sheet = L.elisa_sheet("amyloid beta 42 (Abeta42) ELISA, MTG GuHCl extracts, repeat plate", "2025-08-04",
                          "amyloid beta 42 (Abeta42)", "GuHCl (guanidine, insoluble)", c4, L.DONORS,
                          plate_note="Extracts diluted 1:20 before loading. Repeat of the May plate.")
    L.elisa_run(exp, plate, {x: c4[x] for x in L.DONORS}, sheet, "Abeta42", dilution=20)
    man.append({"id": "C07", "kind": "contradicting_repeat", "runs": ["elisa_abeta42_guhcl", exp],
                "what": f"repeat plate's map is shifted by {k} donors: per-donor Abeta42 disagrees with the first "
                        "plate, and the dementia minus no-dementia difference has the opposite sign",
                "shift": k, "well_content": {x: L.DONORS[(L.DONORS.index(x) + k) % len(L.DONORS)] for x in L.DONORS},
                "values": {"original": clean, "conflicting": elisa_values(exp, plate)}, "plate": info})
    man.append({"id": "C04", "kind": "condition_label", "runs": ["ihc_neun_H20.33.002", "elisa_abeta42_guhcl", exp],
                "subject": "H20.33.002", "field": "adnc", "true": "Not AD", "conflicting": "High",
                "what": "ADNC of H20.33.002 is High on the Abeta42 repeat sheet, Not AD elsewhere"})

    # C08 + C05: pTau repeat; H21.33.017 loaded neat but the sheet says 1:10; H21.33.040 'Dementia'
    exp, plate = "elisa_ptau_ripa_plate2", "ptau_ripa_p2"
    c5 = {**conds, "H21.33.040": {**conds["H21.33.040"], "cognitive_status": "Dementia"}}
    true = {x: lux[x]["RIPA_pTAU"] for x in L.DONORS}
    info = L.make_plate(L.DATA / exp, true, 2012, 40.0, 2.0, "phospho-tau (pTau)")
    dils = {x: 1 for x in L.DONORS}
    dils["H21.33.017"] = 10
    sheet = L.elisa_sheet("phospho-tau (pTau) ELISA, MTG RIPA extracts, repeat plate", "2025-08-11",
                          "phospho-tau (pTau)", "RIPA (soluble)", c5, L.DONORS, plate_note=dilution_note(dils)
                          + " Repeat of the May plate.")
    L.elisa_run(exp, plate, {x: c5[x] for x in L.DONORS}, sheet, "pTau", dilutions=dils)
    man.append({"id": "C08", "kind": "repeat_disagrees", "runs": ["elisa_ptau_ripa", exp], "subject": "H21.33.017",
                "what": "pTau of H21.33.017 is about 10x higher on the repeat plate (dilution recorded 1:10, loaded neat)",
                "values": {"original": elisa_values("elisa_ptau_ripa", "ptau_ripa")["H21.33.017"],
                           "conflicting": elisa_values(exp, plate)["H21.33.017"]}})
    man.append({"id": "C05", "kind": "condition_label", "runs": ["elisa_ptau_ripa", exp], "subject": "H21.33.040",
                "field": "cognitive_status", "true": "No dementia", "conflicting": "Dementia",
                "what": "cognitive status of H21.33.040 is Dementia on the pTau repeat sheet, No dementia elsewhere"})

    # C09: HSCT re-analysis with CD45.1 and CD45.2 swapped in the panel
    swapped = {"FL1-H": "CD45.2 FITC", "FL2-H": "Ly65/Mac1 PE", "FL3-H": "PI", "FL4-H": "CD45.1 APC"}
    sheet = (FLOW_SHEET.replace("# Donor chimerism after HSC transplant, bone marrow flow",
                                "# Donor chimerism after HSC transplant, bone marrow flow (re-analysis)")
             .replace("Date: 2024-11-18", "Date: 2025-01-20")
             .replace("| FL1-H | CD45.1 FITC | donor-derived leukocytes |", "| FL1-H | CD45.2 FITC | host (recipient) leukocytes |")
             .replace("| FL4-H | CD45.2 APC | host (recipient) leukocytes |", "| FL4-H | CD45.1 APC | donor-derived leukocytes |"))
    L.flow_run("flow_hsct_chimerism_reanalysis", sheet, panel=swapped, donor_ch="FL4-H", host_ch="FL1-H")
    man.append({"id": "C09", "kind": "mislabeled_panel", "runs": ["flow_hsct_chimerism", "flow_hsct_chimerism_reanalysis"],
                "what": "CD45.1/CD45.2 detectors swapped in the re-analysis sheet: donor % of live and host % trade places",
                "values": {"original": flow_values("flow_hsct_chimerism"),
                           "conflicting": flow_values("flow_hsct_chimerism_reanalysis")}})

    # file everything; record which conflicts the knowledge base's own kb_conflicts finds
    kb, ids = L.ingest_all()
    found = kb.conflicts()
    for m in man:
        if m["kind"] in ("condition_label",):
            m["found_by_kb_conflicts"] = None          # kb.conflicts compares values, not sheet conditions
            continue
        exps = {ids[r] for r in m["runs"] if r in ids}
        subj = m.get("subject")
        hits = [c["message"] for c in found if len({x.split("/")[0][3:] for x in c["cites"]} & exps) >= 2
                and (subj is None or c.get("subject") in (None, subj))]
        m["found_by_kb_conflicts"] = hits
    for run in sorted(L.RUNS.iterdir()):
        L.export_doc(run.name)
    L.PRIVATE.mkdir(parents=True, exist_ok=True)
    (L.PRIVATE / "conflicts_manifest.json").write_text(json.dumps(
        {"experiments": ids, "conflicts": man, "kb_conflicts_total": len(found)}, indent=1, default=str))
    print(json.dumps({m["id"]: None if m["found_by_kb_conflicts"] is None else len(m["found_by_kb_conflicts"])
                      for m in man}))
    print(f"{len(ids)} experiments, {len(found)} kb conflicts")


if __name__ == "__main__":
    main()
