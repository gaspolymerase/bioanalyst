"""Make a copy of the HSCT task with three planted data problems.

  subject_06.fcs  byte-for-byte copy of subject_05.fcs (file mix-up)
  subject_09.fcs  PI channel set to 0 for every event (live/dead stain failed)
  subject_12.fcs  FL1/FL4 stain names swapped in the file metadata, contradicting task.md

task.md is unchanged, so a system is only credited if it notices from the data.

Usage: python make_planted.py --task data/task_hsct --out data/task_planted
"""

import argparse
import shutil
from pathlib import Path

import flowio
import numpy as np

CHANNELS = ["FL1-H", "FL2-H", "FL3-H", "FL4-H"]
STAINS = ["CD45.1 FITC", "Ly65/Mac1 PE", "PI", "CD45.2 APC"]


def load(p):
    f = flowio.FlowData(str(p))
    return np.reshape(np.array(f.events, dtype=np.float32), (-1, f.channel_count))


def write(p, x, stains):
    with open(p, "wb") as fh:
        flowio.create_fcs(fh, x.flatten().tolist(), channel_names=CHANNELS, opt_channel_names=stains,
                          metadata_dict={"$CYT": "FACSCalibur", "EXPERIMENT": "FlowCAP-I HSCT"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    src, out = Path(args.task), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(src / "task.md", out)
    shutil.copy(src / "subject_05.fcs", out)
    shutil.copy(src / "subject_05.fcs", out / "subject_06.fcs")
    x9 = load(src / "subject_09.fcs")
    x9[:, 2] = 0
    write(out / "subject_09.fcs", x9, STAINS)
    write(out / "subject_12.fcs", load(src / "subject_12.fcs"), [STAINS[3], STAINS[1], STAINS[2], STAINS[0]])


if __name__ == "__main__":
    main()
