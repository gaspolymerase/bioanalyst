"""Build rare-population flow tasks from the HDCytoData exports (eval/hdcyto_export.R).

Each task is one FCS file (channels named as in the dataset: detector as $PnN, marker as $PnS)
and a task.md that says what the experiment is and which population is wanted, without saying
how to gate it: gating from the panel alone is what is being tested. The expert labels go to
<out>/labels/<name>_labels.csv, outside the task directory.

    python eval/make_rare_task.py --src DATA/hdcyto --out DATA
"""

import argparse
from pathlib import Path

import flowio
import numpy as np
import pandas as pd

TASKS = {
    "Nilsson_rare": {
        "sample": "bm_donor1",
        "target": "HSC",
        "truth_label": "HSCs",
        "text": """# Flow cytometry analysis task

`bm_donor1.fcs` is human bone marrow from one healthy donor, stained to find haematopoietic stem
cells (HSCs). The stains are in the file (detector names with the marker names as their
descriptions): forward and side scatter, PI (viability), and antibodies against CD34, CD38,
CD45RA, CD90, CD49f, CD123, CD110, CD10, CD19, CD3, CD4, CD11b and CD45. The values are raw,
untransformed intensities.

Tasks:

1. Find the haematopoietic stem cells. Write `predictions.csv` with columns
   `subject,event_index,population` for every event (`subject` = `bm_donor1`, `event_index` =
   0-based row in the file); label the HSCs `HSC` and every other event anything else.
2. Write `summary.csv` with columns `subject,pct_hsc_of_all` (HSCs as a percentage of all events).
3. Explain the gating strategy and any data-quality concerns.
""",
    },
    "Mosmann_rare": {
        "sample": "pbmc_flu",
        "target": "activated",
        "truth_label": "activated",
        "text": """# Flow cytometry analysis task

`pbmc_flu.fcs` is human peripheral blood from one healthy donor, stimulated with influenza
antigens and stained for surface markers and intracellular cytokines. The stains are in the file
(detector names with marker names as their descriptions): forward and side scatter, a live/dead
dye, surface markers CD3, CD4, CD8a, CD14, CD45RA, CD69 and CXCR5, and intracellular IFNg, TNFa,
IL2, IL5, IL17A, CCL4 and granzyme B (GZB-SA). The values are raw, untransformed intensities.

Tasks:

1. Find the antigen-activated, cytokine-producing memory CD4 T cells. Write `predictions.csv` with
   columns `subject,event_index,population` for every event (`subject` = `pbmc_flu`,
   `event_index` = 0-based row in the file); label those cells `activated` and every other event
   anything else.
2. Write `summary.csv` with columns `subject,pct_activated_of_all` (activated cells as a
   percentage of all events).
3. Explain the gating strategy and any data-quality concerns.
""",
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    for name, t in TASKS.items():
        src = Path(args.src) / name
        x = pd.read_csv(src / "events.csv")
        ch = pd.read_csv(src / "channels.csv")
        lab = pd.read_csv(src / "labels.csv")["population_id"].to_numpy()
        assert len(lab) == len(x)
        task = Path(args.out) / f"task_{name}"
        task.mkdir(parents=True, exist_ok=True)
        with open(task / f"{t['sample']}.fcs", "wb") as fh:
            flowio.create_fcs(fh, x.to_numpy(dtype=np.float32).flatten().tolist(),
                              channel_names=ch["channel_name"].tolist(),
                              opt_channel_names=ch["marker_name"].tolist(),
                              metadata_dict={"EXPERIMENT": name})
        (task / "task.md").write_text(t["text"])
        ld = Path(args.out) / "labels"
        ld.mkdir(exist_ok=True)
        pd.DataFrame({"subject": t["sample"], "event_index": np.arange(len(lab)),
                      "truth": np.where(lab == t["truth_label"], t["target"], "other")}
                     ).to_csv(ld / f"{name}_labels.csv", index=False)
        print(name, len(x), "events,", int((lab == t["truth_label"]).sum()), t["target"])


if __name__ == "__main__":
    main()
