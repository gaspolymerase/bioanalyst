"""Replay a stored BenchAnalyst scRNA run with the current tools: re-execute the run's recorded tool calls
(trajectory.jsonl) in order through the tool registry, on the task's data, and score the last cell_labels.csv
written against the author labels (ARI on the cells kept, as eval/score_annotation.py).

    python eval/scrna_replay.py --run RUN_DIR --data TASK_DIR --labels LABELS.csv --out OUT_DIR [--no-auto-sample]

Every scrna_* call is executed, and the study tools that change state (exclude_samples, record_conditions,
write_values_csv); reading, verifying, citing and finishing are skipped. A change that only acts through what the
model would choose next is not measured this way. --no-auto-sample turns off scrna_load's automatic donor/sample
column (it renames the samples that the run's later calls name). Leiden clustering needs igraph, as in the runs;
without it the tools fall back to Louvain and the replay will not reproduce the recorded clusters.
Used for eval/SCRNA-DIAGNOSIS-2.md (section 5) and eval/SCRNA-DIAGNOSIS-3.md, which also reports the cluster-level
decomposition of the last cell_labels write (ceiling, collapse, over_split; `decompose`).
"""

import argparse
import inspect
import json
import sys
from pathlib import Path

import pandas as pd
from sklearn.metrics import adjusted_rand_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

STATE_TOOLS = {"exclude_samples", "record_conditions", "write_values_csv"}


def calls(run_dir):
    """(turn, tool, arguments) of every tool call the run made, in order; arguments None when not valid JSON."""
    out = []
    for line in (Path(run_dir) / "trajectory.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e.get("event") != "assistant":
            continue
        for tc in e.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = None
            out.append((e.get("turn"), tc["function"]["name"], args))
    return out


def ari(labels_csv, cells_csv):
    truth = pd.read_csv(labels_csv, dtype={"cell_id": str})
    pred = pd.read_csv(cells_csv, dtype={"cell_id": str})
    pred.columns = [c.strip().lower() for c in pred.columns]
    m = truth.merge(pred[["cell_id", "cell_type"]].rename(columns={"cell_type": "pred"}), on="cell_id", how="left")
    m["pred"] = m["pred"].fillna("removed").astype(str)
    k = m[m["pred"].str.lower() != "removed"]
    return round(float(adjusted_rand_score(k["cell_type"], k["pred"])), 4)


def decompose(labels_csv, cells_csv):
    """The cluster-level decomposition of eval/SCRNA-DIAGNOSIS-2.md (section 1) on a cell_labels table with a cluster
    column: ceiling (clusters named by their majority author type), collapse (ARI gained by splitting each label by
    its clusters' majority author type), over_split (ARI gained by merging labels of the same majority author type)."""
    truth = pd.read_csv(labels_csv, dtype={"cell_id": str})
    pred = pd.read_csv(cells_csv, dtype={"cell_id": str})
    m = truth.merge(pred[["cell_id", "cluster", "cell_type"]].rename(columns={"cell_type": "pred"}), on="cell_id",
                    how="left")
    m["pred"] = m["pred"].fillna("removed").astype(str)
    k = m[m["pred"].str.lower() != "removed"].copy()
    base = adjusted_rand_score(k["cell_type"], k["pred"])
    maj = k.groupby("pred")["cell_type"].agg(lambda s: s.value_counts().index[0])
    k["cluster"] = k["cluster"].astype(str)
    mc = k["cluster"].map(k.groupby("cluster")["cell_type"].agg(lambda s: s.value_counts().index[0]))
    return {"ceiling": round(float(adjusted_rand_score(k["cell_type"], mc)), 4),
            "collapse": round(float(adjusted_rand_score(k["cell_type"], k["pred"] + "|" + mc) - base), 4),
            "over_split": round(float(adjusted_rand_score(k["cell_type"], k["pred"].map(maj)) - base), 4),
            "n_labels": int(k["pred"].nunique()), "n_clusters": int(k["cluster"].nunique())}


def replay(run_dir, data_dir, out_dir, auto_sample=True):
    from benchanalyst import tools as T
    from benchanalyst.assays import scrna
    if not auto_sample:
        if "auto_sample_key" in inspect.signature(scrna.ScrnaSession.load).parameters:
            load = scrna.ScrnaSession.load

            def no_auto(self, *a, **kw):
                kw["auto_sample_key"] = False
                return load(self, *a, **kw)
            scrna.ScrnaSession.load = no_auto
    out_dir = Path(out_dir)
    (out_dir / "cell_labels.csv").unlink(missing_ok=True)
    full = out_dir / "_full_cell_labels.csv"
    full.unlink(missing_ok=True)
    table = scrna.ScrnaSession.table
    if not getattr(table, "_keeps_full", False):
        def keep_full(self, what, *a, **kw):     # the whole cell_labels table (with clusters) at every write
            df = table(self, what, *a, **kw)
            if what == "cell_labels":
                df.to_csv(self._replay_full, index=False)
            return df
        keep_full._keeps_full = True
        scrna.ScrnaSession.table = keep_full
    scrna.ScrnaSession._replay_full = full
    ws = T.Workspace(data_dir, out_dir)
    log = []
    for turn, name, args in calls(run_dir):
        if not (name.startswith("scrna_") or name in STATE_TOOLS):
            continue
        if args is None:
            log.append({"turn": turn, "tool": name, "error": "arguments were not JSON"})
            continue
        text, err = T.execute(ws, name, args)
        log.append({"turn": turn, "tool": name, "error": text[:200] if err else None})
    return log


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-auto-sample", action="store_true")
    a = ap.parse_args()
    log = replay(a.run, a.data, a.out, auto_sample=not a.no_auto_sample)
    res = {"run": a.run, "calls": len(log), "failed_calls": sum(1 for c in log if c["error"]),
           "ari": ari(a.labels, Path(a.out) / "cell_labels.csv") if (Path(a.out) / "cell_labels.csv").exists() else None,
           "ari_recorded": ari(a.labels, Path(a.run) / "cell_labels.csv")}
    if (Path(a.out) / "_full_cell_labels.csv").exists():
        res.update(decompose(a.labels, Path(a.out) / "_full_cell_labels.csv"))
    (Path(a.out) / "replay.json").write_text(json.dumps({**res, "log": log}, indent=1))
    print(json.dumps(res))


if __name__ == "__main__":
    main()
