"""Accuracy table of the recent-paper evaluation (eval/RECENT-PAPERS-EVAL.md) from eval/recent_papers/results/*.json:
one row per task with the module-only results (module, module_v2, ...), each agent run per arm and the arm's mean:
<model>-r<k> -> agent_r<k>, <model>-<tag>-r<k> -> <tag>_r<k>, any other <arm>-r<k> -> <arm>_r<k>.
Also writes results/summary.csv.

    .venv/bin/python eval/recent_papers/summarize.py [--model claude-sonnet-5-5]
"""

import argparse
import json
import re
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
FAMILY = {"flow": "cytometry & omics", "scrna": "cytometry & omics", "bulk": "cytometry & omics",
          "prot": "cytometry & omics", "qpcr": "molecular", "elisa": "plate assays", "multiplex": "plate assays",
          "platereader": "plate assays", "westernblot": "molecular", "gel": "molecular", "if": "imaging",
          "ihc": "imaging", "zstack": "imaging", "calcium": "imaging", "survival": "in vivo", "tumour": "in vivo"}


def _arm_column(label, model):
    """Column name for a result label: module / module_vN as they are; '<model>-r<k>' -> agent_r<k>,
    '<model>-patched-r<k>' -> patched_r<k>, '<model>-<tag>-r<k>' -> <tag>_r<k>, any other '<arm>-r<k>' -> <arm>_r<k>
    (e.g. an Opus arm). Other labels (post-hoc module variants, -strict copies) are not columns."""
    if label == "module" or re.fullmatch(r"module_v\d+", label):
        return label
    m = re.fullmatch(r"(.+)-r(\d+)", label)
    if not m:
        return None
    arm, k = m.groups()
    if arm == model:
        return f"agent_r{k}"
    if arm.startswith(model + "-"):
        return f"{arm[len(model) + 1:]}_r{k}"
    return f"{arm}_r{k}"


def load(model):
    rows = {}
    for f in sorted(RES.glob("*.json")):
        if f.name == "summary.json":
            continue
        d = json.loads(f.read_text())
        task = d.get("task")
        if not task or "accuracy" not in d or not f.stem.startswith(task + "_"):
            continue
        col = _arm_column(f.stem[len(task) + 1:], model)
        if not col:
            continue
        r = rows.setdefault(task, {"task": task, "assay": d.get("assay"), "paper": d.get("paper"), "year": d.get("year"),
                                   "doi": d.get("doi"), "family": FAMILY.get(task.split("_")[0], "")})
        r[col] = d["accuracy"]
    df = pd.DataFrame(rows.values())
    runs = sorted({c.rsplit("_r", 1)[0] for c in df.columns if re.fullmatch(r".+_r\d+", c)},
                  key=lambda a: (a != "agent", a != "patched", a != "fixed", a))
    order = ["family", "task", "assay", "year"] + sorted(c for c in df.columns if c.startswith("module"))
    for arm in runs:
        cols = sorted(c for c in df.columns if re.fullmatch(re.escape(arm) + r"_r\d+", c))
        df[f"{arm}_mean"] = df[cols].mean(axis=1)
        order += cols + [f"{arm}_mean"]
    order += ["paper", "doi"]
    return df[[c for c in order if c in df.columns]].sort_values(["family", "task"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-sonnet-5-5")
    a = ap.parse_args()
    df = load(a.model)
    df.to_csv(RES / "summary.csv", index=False)
    num = [c for c in df.columns if c not in ("family", "task", "assay", "year", "paper", "doi")]
    show = df[["task"] + num].copy()
    for c in num:
        show[c] = show[c].map(lambda v: "" if pd.isna(v) else f"{v:.2f}")
    print("| " + " | ".join(show.columns) + " |")
    print("|" + "---|" * len(show.columns))
    for r in show.itertuples(index=False):
        print("| " + " | ".join(str(v) for v in r) + " |")
    print()
    print("means over tasks:", {c: round(float(df[c].mean()), 3) for c in num if df[c].notna().any()})


if __name__ == "__main__":
    main()
