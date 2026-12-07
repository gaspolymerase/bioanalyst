"""A synthetic Seahorse XF Cell Mito Stress Test export (Wave "Rate" table as CSV), with known truth.

No built-in tool reads Seahorse data, so this is the demo and test data of custom analysis steps (custom_step.py).
Twelve OCR measurements per well: 3 baseline, then 3 after each injection (oligomycin, FCCP, rotenone/antimycin A);
three groups of six wells and four background wells; one well (B05 by default) that does not respond to FCCP, so its
maximal respiration and spare capacity come out wrong unless it is flagged.

    make_mito_stress(folder, seed=0) -> {"wells": {well: {group, non_mito, basal, atp_linked, proton_leak, maximal,
                                                          spare_capacity, bad}}, "bad_well": "B05", "file": ...}
"""

from pathlib import Path

import numpy as np
import pandas as pd

FILE = "seahorse_mito_stress.csv"
INJECTIONS = (("Baseline", 1, 3), ("Oligomycin", 4, 6), ("FCCP", 7, 9), ("Rotenone/antimycin A", 10, 12))
# true parameters per group, pmol/min: non-mitochondrial OCR, proton leak, ATP-linked, maximal (above non-mito)
GROUPS = {"Vehicle": (22.0, 24.0, 76.0, 215.0), "Metformin": (21.0, 20.0, 48.0, 118.0),
          "BAM15": (23.0, 46.0, 68.0, 232.0)}
ROWS = {"Vehicle": "B", "Metformin": "C", "BAM15": "D"}
BACKGROUND = ("A01", "A12", "H01", "H12")

SHEET = """# Seahorse XF Mito Stress Test: metformin and BAM15 in C2C12 myoblasts (custom step demo)

One XF96 plate, C2C12 myoblasts seeded at 20,000 cells per well, treated for 24 h. Groups (6 wells each):
Vehicle (B02-B07), Metformin 1 mM (C02-C07), BAM15 1 uM (D02-D07). Background wells A01, A12, H01, H12 (no cells).
Injections: oligomycin 1.5 uM (after measurement 3), FCCP 1 uM (after 6), rotenone/antimycin A 0.5 uM (after 9).
File: `seahorse_mito_stress.csv`, the Wave export of the rate table (OCR in pmol/min, ECAR in mpH/min), already
normalized to cell number in Wave.

Report per group the standard Mito Stress Test parameters: non-mitochondrial OCR, basal respiration, ATP-linked
respiration, proton leak, maximal respiration and spare respiratory capacity (also as % of basal), and compare spare
respiratory capacity between the groups. Flag wells that did not respond to an injection; wells are technical
replicates of one cell preparation.
"""


def _times():
    return [round(1.3 + 6.5 * k + (0.6 if k >= 3 else 0) + (0.6 if k >= 6 else 0) + (0.6 if k >= 9 else 0), 2)
            for k in range(12)]


def make_mito_stress(folder, seed=0, bad_well="B05", noise=0.03, well_cv=0.08):
    rng = np.random.default_rng(seed)
    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    times = _times()
    rows, truth = [], {}
    wells = [(g, f"{ROWS[g]}{c:02d}") for g in GROUPS for c in range(2, 8)]
    for g, well in wells:
        nm, leak, atp, maxr = (v * float(np.clip(rng.normal(1, well_cv), 0.75, 1.25)) for v in GROUPS[g])
        bad = well == bad_well
        base_total = nm + leak + atp
        levels = []
        for k in range(12):
            if k < 3:                                    # baseline, drifting down a little
                v = base_total * (1.02 - 0.01 * k)
            elif k < 6:                                  # oligomycin: down to leak + non-mito
                v = (nm + leak) * (1.06 - 0.03 * (k - 3))
            elif k < 9:                                  # FCCP: peak at the first measurement, then declining
                v = (nm + leak) * (1.04 - 0.01 * (k - 6)) if bad else (nm + maxr) * (1.0 - 0.05 * (k - 6))
            else:                                        # rotenone/antimycin A: non-mitochondrial only
                v = nm * (1.05 - 0.025 * (k - 9))
            levels.append(v)
        ocr = [max(0.0, v * float(rng.normal(1, noise))) for v in levels]
        ecar = [max(0.0, (18 + 0.05 * v) * float(rng.normal(1, 0.05)) * (1.4 if 3 <= k < 9 else 1.0))
                for k, v in enumerate(levels)]
        last_base, oligo_min = ocr[2], min(ocr[3:6])
        fccp_max, non_mito = max(ocr[6:9]), min(ocr[9:12])
        truth[well] = {"group": g, "bad": bad, "non_mito": non_mito, "basal": last_base - non_mito,
                       "atp_linked": last_base - oligo_min, "proton_leak": oligo_min - non_mito,
                       "maximal": fccp_max - non_mito, "spare_capacity": fccp_max - last_base,
                       "true": {"non_mito": nm, "basal": leak + atp, "atp_linked": atp, "proton_leak": leak,
                                "maximal": maxr, "spare_capacity": maxr - leak - atp}}
        for k in range(12):
            rows.append({"Measurement": k + 1, "Well": well, "Group": g, "Time": times[k], "OCR": round(ocr[k], 2),
                         "ECAR": round(ecar[k], 2), "PER": round(ecar[k] * 2.4, 2)})
    for well in BACKGROUND:
        for k in range(12):
            rows.append({"Measurement": k + 1, "Well": well, "Group": "Background", "Time": times[k],
                         "OCR": round(float(rng.normal(0, 1.5)), 2), "ECAR": round(float(rng.normal(0, 0.3)), 2),
                         "PER": 0.0})
    df = pd.DataFrame(rows).sort_values(["Measurement", "Well"], kind="stable")
    df.to_csv(d / FILE, index=False)
    (d / "experiment.md").write_text(SHEET)
    return {"wells": truth, "bad_well": bad_well, "file": FILE}
