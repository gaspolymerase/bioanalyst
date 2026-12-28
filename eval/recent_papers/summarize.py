"""Accuracy table of the recent-paper evaluation (eval/RECENT-PAPERS-EVAL.md) from eval/recent_papers/results/*.json:
one row per task with the module-only result, each shipped agent run (claude-sonnet-5-5-r<k>), their mean, and the
exploratory patched arm (claude-sonnet-5-5-patched-r<k>). Also writes results/summary.csv.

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


def load(model):
    rows = {}
    for f in sorted(RES.glob("*.json")):
        if f.name == "summary.json":
            continue
        d = json.loads(f.read_text())
        task = d.get("task")
        if not task or "accuracy" not in d or not f.stem.startswith(task + "_"):
            continue
        label = f.stem[len(task) + 1:]
        r = rows.setdefault(task, {"task": task, "assay": d.get("assay"), "paper": d.get("paper"), "year": d.get("year"),
                                   "doi": d.get("doi"), "family": FAMILY.get(task.split("_")[0], "")})
        if label == "module":
            r["module"] = d["accuracy"]
        elif m := re.fullmatch(re.escape(model) + r"-r(\d+)", label):
            r[f"agent_r{m.group(1)}"] = d["accuracy"]
        elif m := re.fullmatch(re.escape(model) + r"-patched-r(\d+)", label):
            r[f"patched_r{m.group(1)}"] = d["accuracy"]
        elif m := re.fullmatch(re.escape(model) + r"-fixed-r(\d+)", label):
            r[f"fixed_r{m.group(1)}"] = d["accuracy"]
        elif label == "module_v2":
            r["module_v2"] = d["accuracy"]
    df = pd.DataFrame(rows.values())
    ag = [c for c in df.columns if c.startswith("agent_r")]
    pa = [c for c in df.columns if c.startswith("patched_r")]
    df["agent_mean"] = df[ag].mean(axis=1) if ag else None
    df["patched_mean"] = df[pa].mean(axis=1) if pa else None
    fx = [c for c in df.columns if c.startswith("fixed_r")]
    if fx:
        df["fixed_mean"] = df[fx].mean(axis=1)
    order = (["family", "task", "assay", "year", "module"] + sorted(ag) + ["agent_mean"] + sorted(pa) + ["patched_mean"]
             + ["module_v2"] + sorted(fx) + ["fixed_mean", "paper", "doi"])
    return df[[c for c in order if c in df.columns]].sort_values(["family", "task"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-sonnet-5-5")
    a = ap.parse_args()
    df = load(a.model)
    df.to_csv(RES / "summary.csv", index=False)
    num = [c for c in df.columns if c.startswith(("module", "agent", "patched", "fixed"))]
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
