"""Build the clean SEA-AD stand-in lab: 16 analyses through BenchAnalyst's tools, no model.

- 13 NeuN IHC runs, one per donor slide (the tiles of task_seaad_<donor>_NEUN), lab SOP settings
  (segment on 'od', one DAB threshold per slide 'auto_batch': the settings PROTOCOL.md's Nov 4
  shakeout found to work);
- 2 ELISA plates on MTG extracts of the same 13 donors: Abeta42 (GuHCl fraction) and pTau (RIPA
  fraction). The plates are simulated with the same reader model as benchanalyst.synth_elisa, with
  each donor's true concentration set to its SEA-AD Luminex value (public, raw_seaad_meta/); each run
  compares ADNC High (yes) vs the others;
- 1 flow run: FlowCAP-I HSCT (4 mice), eval/rule_policy_hsct.py's rules.

Every experiment sheet carries the donor conditions from the SEA-AD donor metadata. Then
plant_conflicts.py adds the conflicting analyses, and `--ingest` (or plant_conflicts.py) files every
run in the knowledge base and writes the baseline documents.

    PY=~/Code/cs2680-eval/project/.venv/bin/python
    $PY eval/kb/build_lab.py [--only ihc,elisa,flow] [--donors H20.33.001,...]
"""

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab as L  # noqa: E402

IHC_START = date(2025, 2, 3)
ELISA = {
    # exp: (plate name, Luminex column, analyte for the KB, analyte in the sheet, fraction,
    #       top standard, fold, dilution, seed, date)
    "elisa_abeta42_guhcl": ("abeta42_guhcl", "GuHCl_ABeta42", "Abeta42", "amyloid beta 42 (Abeta42)",
                            "GuHCl (guanidine, insoluble)", 200.0, 2.0, "pilot", 2001, "2025-05-12"),
    "elisa_ptau_ripa": ("ptau_ripa", "RIPA_pTAU", "pTau", "phospho-tau (pTau)", "RIPA (soluble)",
                        40.0, 2.0, 1, 2002, "2025-05-19"),
}


def build_ihc(conds, donors):
    for i, d in enumerate(L.DONORS):
        if d not in donors:
            continue
        when = (IHC_START + timedelta(days=7 * (i // 2))).isoformat()
        L.neun_run(f"ihc_neun_{d}", d, L.D / f"task_seaad_{d}_NEUN", conds, f"NeuN IHC, MTG, donor {d}", when)
        print("ihc", d, flush=True)


def pilot_dilution(v):
    """The dilution a pilot plate would pick: 1:50 for high-amyloid extracts, 1:2 otherwise."""
    return 50 if v > 100 else 2


def dilution_note(dils):
    if len(set(dils.values())) == 1:
        return f"Extracts diluted 1:{next(iter(dils.values()))} before loading."
    return ("Extracts diluted before loading, per donor from a pilot plate: "
            + ", ".join(f"{d} 1:{k}" for d, k in sorted(dils.items())) + ".")


def build_elisa(conds, lux):
    L.PRIVATE.mkdir(parents=True, exist_ok=True)
    out = {}
    for exp, (plate, col, analyte_kb, analyte, fraction, top, fold, dil, seed, when) in ELISA.items():
        truth = {d: lux[d][col] for d in L.DONORS}
        dils = {d: pilot_dilution(v) if dil == "pilot" else dil for d, v in truth.items()}
        info = L.make_plate(L.DATA / exp, {d: v / dils[d] for d, v in truth.items()}, seed, top, fold, analyte)
        sheet = L.elisa_sheet(f"{analyte} ELISA, MTG {fraction.split()[0]} extracts, 13 donors", when, analyte,
                              fraction, conds, L.DONORS, plate_note=dilution_note(dils))
        ws, st = L.elisa_run(exp, plate, {d: conds[d] for d in L.DONORS}, sheet, analyte_kb, dilutions=dils)
        dil = dils
        out[exp] = {"plate": plate, "true_conc": truth, "dilution": dil, **info}
        print("elisa", exp, st.get("p"), flush=True)
    return out


FLOW_SHEET = """# Donor chimerism after HSC transplant, bone marrow flow

Date: 2024-11-18
Assay: flow cytometry, 4 colours, no FSC/SSC recorded
Samples: mouse bone marrow, one FCS file per recipient mouse (subject_05, subject_06, subject_09, subject_12)
Transplant: CD45.1 donor marrow into CD45.2 recipients

| Channel | Stain | Meaning |
| --- | --- | --- |
| FL1-H | CD45.1 FITC | donor-derived leukocytes |
| FL2-H | Ly65/Mac1 PE | myeloid cells |
| FL3-H | PI | dead cells (PI-positive) |
| FL4-H | CD45.2 APC | host (recipient) leukocytes |

## Question

Per mouse: % of live cells that are donor-derived, % of donor cells that are Mac1+, % of host cells
that are Mac1+.
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="ihc,elisa,flow")
    ap.add_argument("--donors", default=",".join(L.DONORS))
    args = ap.parse_args()
    L.check_sources()
    conds = L.donor_metadata()
    only = set(args.only.split(","))
    if "ihc" in only:
        build_ihc(conds, set(args.donors.split(",")))
    if "elisa" in only:
        info = build_elisa(conds, L.luminex())
        (L.PRIVATE / "elisa_plates_clean.json").write_text(json.dumps(info, indent=1))
    if "flow" in only:
        L.flow_run("flow_hsct_chimerism", FLOW_SHEET)
        print("flow done")


if __name__ == "__main__":
    main()
