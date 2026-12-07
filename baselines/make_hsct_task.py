"""Build the shared baseline task from FlowCAP-I HSCT (CRAN package ks, dataset hsct).

FlowRepository now requires a login for FCS downloads, so the public copy of the
FlowCAP-I HSCT events with expert labels that ships in ks is used instead.

Writes one FCS file per mouse plus task.md into <out>/task_hsct/ (what every tool
sees) and the expert labels into <out>/labels/hsct_labels.csv (what only the
scorer sees).

Usage: python make_hsct_task.py --rda data/ks/data/hsct.RData --out data
"""

import argparse
from pathlib import Path

import flowio
import numpy as np
import pandas as pd
import rdata

CHANNELS = [
    # ($PnN, $PnS) as a cytometer would write them
    ("FL1-H", "CD45.1 FITC"),
    ("FL2-H", "Ly65/Mac1 PE"),
    ("FL3-H", "PI"),
    ("FL4-H", "CD45.2 APC"),
]

TASK = """# Flow cytometry analysis task

The four FCS files are mouse bone marrow from a haematopoietic stem cell
transplant experiment, one file per recipient mouse (subject_05, subject_06,
subject_09, subject_12).

Panel (no FSC/SSC were recorded):

| Channel | Stain | Meaning |
| --- | --- | --- |
| FL1-H | CD45.1 FITC | donor-derived leukocytes |
| FL2-H | Ly65/Mac1 PE | myeloid cells |
| FL3-H | PI | dead cells (PI-positive) |
| FL4-H | CD45.2 APC | host (recipient) leukocytes |

Tasks:

1. Gate the cell populations in each file and assign every event to a population.
   Write `predictions.csv` with columns `subject,event_index,population`
   (`event_index` = 0-based row of the event in its FCS file).
2. For each mouse, report:
   - the percentage of live cells that are donor-derived (CD45.1+),
   - the percentage of live donor cells that are Ly65/Mac1+,
   - the percentage of live host cells that are Ly65/Mac1+.
   Write these to `summary.csv` with columns
   `subject,pct_donor_of_live,pct_mac1_of_donor,pct_mac1_of_host`.
3. Explain your gating strategy and any data-quality concerns.
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rda", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    m = np.asarray(next(iter(rdata.read_rda(args.rda).values())))
    df = pd.DataFrame(m, columns=["fl1", "fl2", "fl3", "fl4", "label", "subject"])
    df[["label", "subject"]] = df[["label", "subject"]].astype(int)

    task_dir = Path(args.out) / "task_hsct"
    label_dir = Path(args.out) / "labels"
    task_dir.mkdir(parents=True, exist_ok=True)
    label_dir.mkdir(parents=True, exist_ok=True)

    # FlowCAP label numbers are cluster IDs assigned per file (label 2 is donor in
    # mouse 5 but host in mouse 6), so each expert cluster is named per mouse from
    # its own medians: 0 = PI-high (dead), donor if CD45.1 > CD45.2, Mac1+ if PE > 400.
    med = df.groupby(["subject", "label"])[["fl1", "fl2", "fl4"]].median()
    names = {}
    for (subj, lab), r in med.iterrows():
        if lab == 0:
            names[subj, lab] = "dead"
        else:
            names[subj, lab] = ("donor" if r.fl1 > r.fl4 else "host") + ("_mac1pos" if r.fl2 > 400 else "_mac1neg")
    df["truth_population"] = [names[s, l] for s, l in zip(df.subject, df.label)]

    labels = []
    for subj, g in df.groupby("subject"):
        name = f"subject_{subj:02d}"
        events = g[["fl1", "fl2", "fl3", "fl4"]].to_numpy(dtype=np.float32)
        with open(task_dir / f"{name}.fcs", "wb") as fh:
            flowio.create_fcs(
                fh,
                events.flatten().tolist(),
                channel_names=[n for n, _ in CHANNELS],
                opt_channel_names=[s for _, s in CHANNELS],
                metadata_dict={"$CYT": "FACSCalibur", "EXPERIMENT": "FlowCAP-I HSCT"},
            )
        labels.append(pd.DataFrame({
            "subject": name,
            "event_index": np.arange(len(g)),
            "label": g["label"].to_numpy(),
            "truth_population": g["truth_population"].to_numpy(),
        }))
    (task_dir / "task.md").write_text(TASK)
    pd.concat(labels).to_csv(label_dir / "hsct_labels.csv", index=False)
    print(f"wrote {df.subject.nunique()} FCS files, {len(df)} events")


if __name__ == "__main__":
    main()
