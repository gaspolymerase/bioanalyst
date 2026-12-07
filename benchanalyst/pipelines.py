"""Fixed pipelines with no model, built from the same assay code.

`flow_fixed_thresholds` is the "fixed defaults" ablation: every channel is
split at its deepest density valley (per file), channels without a valley are
skipped, and each event is labelled by its +/- pattern. It knows nothing
about the panel, so it can gate but cannot name populations or answer the
biological question.

`elisa_fixed` runs the ELISA module with the plate map and standards it finds
by file name, for the no-LLM comparison on synthetic plates.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .artifacts import ArtifactStore
from .assays import density
from .assays.elisa import ElisaPlate, read_grid_or_long, read_standards
from .assays.flow import ROOT, FlowSession


def flow_fixed_thresholds(data_dir, out_dir):
    out = Path(out_dir)
    store = ArtifactStore(out)
    fs = FlowSession(store)
    fs.load(sorted(Path(data_dir).glob("*.fcs")))
    frames, used = [], {}
    for s in fs.samples:
        signs = []
        for i, ch in enumerate(fs.channels):
            v = fs._values(s, i, ROOT)
            best = density.best_valley(v)
            if best is None:
                continue
            used.setdefault(s, {})[ch] = best["at"]
            signs.append(np.where(v > best["at"], f"{ch}+", f"{ch}-"))
        lab = (np.array(["".join(t) for t in zip(*signs)]) if signs
               else np.full(fs.samples[s].n, "all"))
        frames.append(pd.DataFrame({"subject": s, "event_index": np.arange(len(lab)), "population": lab}))
    pd.concat(frames).to_csv(out / "predictions.csv", index=False)
    pd.DataFrame([{"subject": s, **t} for s, t in used.items()]).to_csv(out / "thresholds.csv", index=False)
    return {"thresholds": used}


def elisa_fixed(data_dir, out_dir, dilution=1.0):
    d = Path(data_dir)
    store = ArtifactStore(out_dir)
    od = read_grid_or_long(d / "plate.csv")
    layout = read_grid_or_long(d / "layout.csv", "label")
    plate = ElisaPlate(store, "plate", od, layout, read_standards(d / "standards.csv"),
                       {lab: dilution for lab in set(layout.values())})
    res = plate.analyze()
    (Path(out_dir) / "findings.json").write_text(json.dumps([f.to_dict() for f in plate.findings], default=str))
    pd.DataFrame([{"sample": r["sample"], "conc": r.get("conc"), "status": r["status"]}
                  for r in res["samples"]]).to_csv(Path(out_dir) / "concentrations.csv", index=False)
    return res
