"""Draw the v1.2 held-out SEA-AD donors by rule (see eval/HELDOUT-v1.2.md). Prints donor IDs only.

Pool: donors in the quantification workbook's MTG sheet with a NeuN density ("number of NeuN positive cells per
area") in at least one region (84). Already used: H20.33.001 (development) and the 12 held-out donors of the
2026-11-04 draw, reproduced here (numpy default_rng(0).choice(pool without H20.33.001, 12, replace=False)).
The remaining donors are put in a fixed order with default_rng(1).permutation (sorted input); the v1.2 set is the
first 6 in that order that have all five layer rows (Layer1..Layer5-6) with a NeuN value and whose NeuN slide
(.svs and .annotations) is on the public bucket (checked separately, see HELDOUT-v1.2.md). Only completeness is
read from the workbook here, never the values.

    python eval/draw_seaad_v12_donors.py QUANT.xlsx
"""

import sys

import numpy as np
import pandas as pd

COL = "number of NeuN positive cells per area"
LAYERS = ["Layer1", "Layer2", "Layer3", "Layer4", "Layer5-6"]

q = pd.read_excel(sys.argv[1], sheet_name="MTG")
ok = q[q[COL].notna()]
donors = sorted(ok["Donor ID"].astype(str).unique())
pool = [d for d in donors if d != "H20.33.001"]
heldout = sorted(str(d) for d in np.random.default_rng(0).choice(pool, 12, replace=False))
print("pool", len(donors), "| 2026-11-04 held-out draw:", " ".join(heldout))
rest = [d for d in pool if d not in heldout]
order = [str(d) for d in np.random.default_rng(1).permutation(rest)]
complete = {d for d in rest
            if set(LAYERS) <= set(ok.loc[ok["Donor ID"].astype(str) == d, "analysis region"].astype(str))}
print("remaining", len(rest), "| order (default_rng(1)), * = all five layers have a NeuN value:")
print(" ".join(d + ("*" if d in complete else "") for d in order))
