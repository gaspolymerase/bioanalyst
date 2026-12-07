"""Planted data problems for flow cytometry tasks (the robustness set in the proposal).

Takes a clean task directory (FCS files + task.md) and writes a copy with
chosen problems planted, plus a manifest of what was planted next to it
(<out>_planted.json, outside the task directory) for the scorer.

Problems:
  duplicate        one file is a byte copy of another under a different name
  dead_channel     one channel is all zeros in one file (a stain that failed)
  swapped_names    two stain names swapped in one file's metadata (contradicts the sheet)
  swapped_data     two channels' data swapped in one file, names unchanged (a mis-wired detector)
  few_events       one file cut to 300 events
  missing_fmo      the sheet names an FMO control file that is not there
  mislabeled       the sheet gives one sample a condition its data contradicts (needs the
                   knowledge base or a second experiment to catch; listed for completeness)

    python -m benchanalyst.synth_flow --task DIR --out DIR --plant duplicate,dead_channel,...
"""

import argparse
import json
import shutil
from pathlib import Path

import flowio
import numpy as np

PROBLEMS = ("duplicate", "dead_channel", "swapped_names", "swapped_data", "few_events", "missing_fmo",
            "mislabeled")


def _read(p):
    f = flowio.FlowData(str(p))
    x = np.reshape(np.asarray(f.events, dtype=np.float32), (-1, f.channel_count))
    return x, list(f.pnn_labels), [s or "" for s in f.pns_labels], dict(f.text)


def _write(p, x, pnn, pns, text):
    meta = {"$CYT": text.get("cyt", ""), "EXPERIMENT": text.get("experiment", "")}
    with open(p, "wb") as fh:
        flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=pnn,
                          opt_channel_names=pns, metadata_dict={k: v for k, v in meta.items() if v})


def plant(task, out, problems, seed=0, channel=None):
    task, out = Path(task), Path(out)
    rng = np.random.default_rng(seed)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(task, out)
    files = sorted(out.glob("*.fcs"))
    if len(files) < 2:
        raise ValueError("need at least 2 FCS files")
    order = list(rng.permutation(len(files)))
    manifest = []

    def take():
        if not order:
            raise ValueError("more problems than files")
        return files[order.pop()]

    sheet = (out / "task.md").read_text() if (out / "task.md").exists() else ""
    for prob in problems:
        if prob not in PROBLEMS:
            raise ValueError(f"unknown problem {prob}; choose from {PROBLEMS}")
        if prob == "duplicate":
            src, dst = take(), take()
            shutil.copy(src, dst)
            manifest.append({"problem": prob, "samples": [src.stem, dst.stem], "expect": "flow.duplicate_file"})
        elif prob == "dead_channel":
            f = take()
            x, pnn, pns, text = _read(f)
            i = pnn.index(channel) if channel in pnn else int(rng.integers(len(pnn)))
            x[:, i] = 0
            _write(f, x, pnn, pns, text)
            manifest.append({"problem": prob, "samples": [f.stem], "channel": pnn[i], "expect": "flow.dead_channel"})
        elif prob == "swapped_names":
            f = take()
            x, pnn, pns, text = _read(f)
            i, j = rng.choice(len(pnn), 2, replace=False)
            pns[i], pns[j] = pns[j], pns[i]
            _write(f, x, pnn, pns, text)
            manifest.append({"problem": prob, "samples": [f.stem], "channels": [pnn[i], pnn[j]],
                             "expect": "flow.panel_mismatch"})
        elif prob == "swapped_data":
            f = take()
            x, pnn, pns, text = _read(f)
            i, j = rng.choice(len(pnn), 2, replace=False)
            x[:, [i, j]] = x[:, [j, i]]
            _write(f, x, pnn, pns, text)
            manifest.append({"problem": prob, "samples": [f.stem], "channels": [pnn[i], pnn[j]],
                             "expect": "flow.unusual_file"})
        elif prob == "few_events":
            f = take()
            x, pnn, pns, text = _read(f)
            _write(f, x[rng.choice(len(x), min(300, len(x)), replace=False)], pnn, pns, text)
            manifest.append({"problem": prob, "samples": [f.stem], "expect": "flow.few_events"})
        elif prob == "missing_fmo":
            name = "FMO_control.fcs"
            sheet += (f"\n\nAn FMO control for the myeloid marker was acquired in `{name}`; use it to "
                      "set the positive gate.\n")
            manifest.append({"problem": prob, "samples": [], "file": name, "expect": "intake.missing_file"})
        elif prob == "mislabeled":
            f = take()
            sheet += f"\n\nNote: {f.stem} received the vehicle, not the treatment.\n"
            manifest.append({"problem": prob, "samples": [f.stem], "expect": None})
    if sheet:
        (out / "task.md").write_text(sheet)
    (out.parent / f"{out.name}_planted.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plant", required=True)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    print(json.dumps(plant(args.task, args.out, args.plant.split(","), args.seed), indent=1))


if __name__ == "__main__":
    main()
