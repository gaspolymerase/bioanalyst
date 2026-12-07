"""The four assays added after eval-v1.1 (qPCR, plate reader, western blot, immunofluorescence translocation) and flow
compensation with 2-D gates, run with the real model on their synthetic development tasks (known truth), in two modes:
batch (as `benchanalyst analyze`) and interactive (the review cards answered "approve" by a stand-in scientist, so the
review tools are exercised). Development data only: these numbers are for finding what breaks, not a held-out claim.

    source deploy/cluster_env.sh
    .venv/bin/python eval/newassays_realmodel.py OUT [--reps 2] [--only qpcr,plate,...]

Writes OUT/<task>/<mode>_r<rep>/ (the run) and OUT/results.jsonl (one row per run: finished, turns, tool errors,
reviews, wall time, and the comparison with the truth where it is simple).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchanalyst import agent  # noqa: E402
from benchanalyst.agent import AgentConfig  # noqa: E402

DATA = Path(os.environ.get("BENCH_DATA", Path.home() / "Code/cs2680-scratch/benchanalyst-data")) / "dev_newassays"


def build():
    """The development tasks (fixed seeds), made once."""
    from benchanalyst.synth_flow_comp import make_comp_dataset
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_transloc import make_plate
    from benchanalyst.synth_westernblot import make_blot
    makers = {
        "qpcr": lambda d: make_run(d, seed=21, plant=("outlier_well",)),
        "plate": lambda d: make_task(d, seed=21, parts=("viability", "bca")),
        "blot": lambda d: make_blot(d, seed=21, total_protein=True, tp_offset=10),
        "transloc": lambda d: make_plate(d, seed=21, p_express=1.0),
        "flowcomp": lambda d: make_comp_dataset(d, seed=21),
    }
    for name, mk in makers.items():
        d = DATA / name
        if not d.exists():
            mk(d)
    return list(makers)


_FLOW_TRUTH = None


def _flowcomp_truth():
    """True % CD4 of lymphocytes per sample: the development set rebuilt from its seed (deterministic)."""
    global _FLOW_TRUTH
    if _FLOW_TRUTH is None:
        import tempfile
        from benchanalyst.synth_flow_comp import make_comp_dataset
        tr = make_comp_dataset(Path(tempfile.mkdtemp()) / "fc", seed=21)
        _FLOW_TRUTH = {s: 100.0 * float((v["labels"] == "CD4").sum()) / float(np.isin(v["labels"], ("CD4", "CD8", "DN")).sum())
                       for s, v in tr.items()}
    return _FLOW_TRUTH


def score(task, run):
    """A simple comparison with the truth file next to the task (where one exists)."""
    out = {}
    try:
        if task == "qpcr":
            t = pd.read_csv(DATA / "qpcr_truth.csv")
            f = next(run.glob("fold_changes*.csv"), None)
            if f is not None:
                r = pd.read_csv(f)
                fc = next(c for c in r.columns if "fold" in c.lower())
                m = r.merge(t, on=[c for c in ("sample", "target") if c in r.columns and c in t.columns])
                err = np.abs(np.log2(m[fc].astype(float) / m["true_fold_change"].astype(float)))
                out.update(n=len(m), median_abs_log2_err=round(float(np.nanmedian(err)), 3))
        elif task == "plate":
            t = json.loads((DATA / "plate_truth.json").read_text())
            f = next(run.glob("ic50*.csv"), None)
            if f is not None:
                r = pd.read_csv(f)
                tv = (t.get("viability") or {}).get("ic50", t)
                errs = []
                for _, row in r.iterrows():
                    c = str(row.get("compound"))
                    if c in tv and pd.notna(pd.to_numeric(row.get("ic50"), errors="coerce")):
                        errs.append(abs(np.log10(float(row["ic50"]) / float(tv[c]["ic50"]))))
                out.update(n=len(errs), median_abs_log10_ic50_err=round(float(np.median(errs)), 3) if errs else None)
        elif task == "blot":
            t = pd.read_csv(DATA / "blot_truth.csv")
            f = next(run.glob("ratios*.csv"), None)
            if f is not None:
                r = pd.read_csv(f)
                col = next((c for c in ("target_over_loading", "normalized", "ratio") if c in r.columns), None)
                if col:
                    tp = r.get("loading", pd.Series(dtype=str)).astype(str).str.contains("total", case=False).any()
                    tcol = "target_over_tp" if tp else "target_over_loading"
                    m = r.merge(t[["lane", tcol]].rename(columns={tcol: "truth"}), on="lane")
                    m = m[pd.to_numeric(m[col], errors="coerce").notna()]
                    err = np.abs(np.log2(m[col].astype(float) / m["truth"].astype(float)))
                    out.update(n=len(m), normalized_to="total protein" if tp else "loading band",
                               median_abs_log2_err=round(float(np.median(err)), 3) if len(m) else None)
        elif task == "transloc":
            t = pd.read_csv(DATA / "transloc_truth.csv")
            f = next((x for x in sorted(run.glob("*.csv")) if "ratio" in x.read_text().splitlines()[0]), None)
            if f is not None:
                r = pd.read_csv(f)
                col = next((c for c in r.columns if "ratio" in c and not c.endswith("_sd") and "mean" not in c), None)
                key = next((c for c in ("well", "sample") if c in r.columns), None)
                if col and key:
                    m = r.merge(t, left_on=key, right_on="well", suffixes=("", "_truth"))
                    from scipy.stats import spearmanr
                    out.update(n=len(m), spearman_vs_true_ratio=round(float(spearmanr(m[col], m["true_ratio"])[0]), 3))
        elif task == "flowcomp":
            f = run / "summary.csv"
            if f.exists():
                r = pd.read_csv(f)
                truth = _flowcomp_truth()
                col = next((c for c in r.columns if "cd4" in c.lower()), None)
                key = next((c for c in r.columns if c in ("subject", "sample")), None)
                if col and key:
                    err = [abs(float(v) - truth[str(s)]) for s, v in zip(r[key], r[col]) if str(s) in truth]
                    out.update(n=len(err), median_abs_err_pp=round(float(np.median(err)), 2) if err else None)
        out["outputs"] = sorted(p.name for p in run.glob("*.csv"))
    except Exception as e:  # noqa: BLE001 - scoring never stops the suite
        out["score_error"] = f"{type(e).__name__}: {e}"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--only", default="")
    ap.add_argument("--modes", default="batch,interactive")
    ap.add_argument("--rescore", action="store_true", help="score the finished runs again into results_rescored.jsonl")
    a = ap.parse_args()
    if a.rescore:
        rows = [json.loads(x) for x in (Path(a.out) / "results.jsonl").read_text().splitlines()]
        with open(Path(a.out) / "results_rescored.jsonl", "w") as f:
            for row in rows:
                row.update(score(row["task"], Path(a.out) / row["task"] / f"{row['mode']}_r{row['rep']}"))
                f.write(json.dumps(row, default=str) + "\n")
                print({k: row.get(k) for k in ("task", "mode", "rep", "finished", "n", "median_abs_log2_err",
                                               "median_abs_log10_ic50_err", "spearman_vs_true_ratio", "normalized_to")})
        return
    tasks = build()
    if a.only:
        tasks = [t for t in tasks if t in a.only.split(",")]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for task in tasks:
        for mode in a.modes.split(","):
            for rep in range(1, a.reps + 1):
                run = out / task / f"{mode}_r{rep}"
                if (run / "meta.json").exists():
                    continue
                cfg = AgentConfig(seed=1000 + rep, temperature=0.7, top_p=0.8, interactive=(mode == "interactive"))
                seen = []
                handler = (lambda req: (seen.append(req.get("kind")), {"decision": "approve"})[1]) if mode == "interactive" else None
                t0 = time.time()
                print(f"{time.strftime('%F %T')} {task} {mode} r{rep}", flush=True)
                try:
                    meta = agent.analyze(DATA / task, run, cfg, review_handler=handler)
                except Exception as e:  # noqa: BLE001
                    meta = {"finished": False, "reason": f"crash: {type(e).__name__}: {e}"}
                row = {"task": task, "mode": mode, "rep": rep, "finished": meta.get("finished"),
                       "reason": meta.get("reason"), "turns": meta.get("turns"), "tool_calls": meta.get("tool_calls"),
                       "tool_errors": meta.get("tool_errors"), "reviews": seen, "wall_s": round(time.time() - t0, 1),
                       **score(task, run)}
                with open(out / "results.jsonl", "a") as f:
                    f.write(json.dumps(row, default=str) + "\n")
                print(json.dumps(row, default=str), flush=True)


if __name__ == "__main__":
    main()
