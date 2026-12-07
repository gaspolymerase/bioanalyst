"""SEA-AD NeuN without a model: the tool calls a sensible model makes, taking the tools' suggestions (2026-11-27).

    python eval/seaad_scripted.py --out DIR [--code PROJECT_DIR] [--objects nuclei|marker] DONOR [DONOR ...]
    python eval/score_seaad_neun.py --pair LABELS DIR/scripted_<donor> ...

Per donor (task folder ~/Code/cs2680-scratch/benchanalyst-data/task_seaad_<donor>_NEUN): ihc_load with the sheet's
pixel size; ihc_qc; exclude_samples for images failing QC (out of focus, mostly background, saturated), as the system
prompt says; ihc_segment on hematoxylin; ihc_positive_cells(DAB, threshold auto_batch, name neun_pos), re-run with
the recommended threshold when the result recommends a different one; record_conditions (layer from the file name);
ihc_summarize group_by layer; ihc_write_table summary.csv with layer and the pooled density when the summary offers
it (the sheet asks to pool each layer's tiles), else the mean density. --code runs another checkout (e.g. a
`git archive` of an earlier commit) to measure before/after with the same calls. Writes DIR/scripted_<donor>/
(summary.csv, recipe.json, findings.json, calls.json with what the model would see of each result).
"""

import argparse
import json
import re
import shutil
import sys
from multiprocessing import Pool
from pathlib import Path

DATA = Path.home() / "Code/cs2680-scratch/benchanalyst-data"
QC_FAIL = ("ihc.out_of_focus", "ihc.mostly_background", "ihc.saturated")


def _call(ws, name, args, log):
    """Run a tool as execute() does (state saved) but keep the full result; log what a model would see."""
    from benchanalyst import tools as T
    out = T.TOOLS[name]["fn"](ws, **args)
    ws.save_state()
    text = json.dumps(T._clean(out), default=str)
    log.append({"tool": name, "args": args, "model_sees": text[:T.MAX_RESULT_CHARS]})
    return json.loads(text)


def run(job):
    code, out_root, donor, objects = job
    if code:
        sys.path.insert(0, str(code))
    import benchanalyst.tools_ihc  # noqa: F401
    import benchanalyst.tools_study  # noqa: F401
    from benchanalyst.tools import Workspace
    task = DATA / f"task_seaad_{donor}_NEUN"
    out = Path(out_root) / f"scripted_{donor}"
    if out.exists():
        shutil.rmtree(out)
    ws = Workspace(task, out)
    ws.sheet_text = (task / "task.md").read_text()
    log = []
    mpp = float(re.search(r"([\d.]+) um per pixel", ws.sheet_text).group(1))
    _call(ws, "ihc_load", {"files": sorted(p.name for p in task.glob("*.tif")), "pixel_size_um": mpp}, log)
    ws.assays["ihc"].figures = False
    _call(ws, "ihc_qc", {}, log)
    bad = sorted({n for f in ws.assays["ihc"].findings if f.code in QC_FAIL for n in f.samples})
    if bad:
        _call(ws, "exclude_samples", {"samples": bad, "reason": "failed image QC"}, log)
    _call(ws, "ihc_segment", {"channel": "hematoxylin"}, log)
    args = {"marker_channel": "DAB", "threshold": "auto_batch", "name": "neun_pos"}
    if objects:
        args["objects"] = objects
    pos = _call(ws, "ihc_positive_cells", args, log)
    rec = (pos.get("recommended_threshold") or {}).get("value")
    used = {r.get("threshold") for r in pos.get("images", [])}
    if rec is not None and used and all(u is not None and abs(u - rec) > 1e-3 for u in used):
        _call(ws, "ihc_positive_cells", {**args, "threshold": str(rec)}, log)
    cond = {n: {"layer": re.search(r"_(Layer[\d-]+)_", n).group(1)} for n in ws.assays["ihc"].images}
    _call(ws, "record_conditions", {"conditions": cond}, log)
    summ = _call(ws, "ihc_summarize", {"group_by": "layer"}, log)
    cols = set().union(*[g.keys() for g in summ.get("groups") or [{}]])
    col = "neun_pos_density_per_mm2_pooled" if "neun_pos_density_per_mm2_pooled" in cols else "neun_pos_density_per_mm2"
    _call(ws, "ihc_write_table", {"filename": "summary.csv", "what": "groups",
                                  "columns": {"layer": "layer", "neun_pos_per_mm2": col}}, log)
    (out / "calls.json").write_text(json.dumps(log, indent=1, default=str))
    return donor, col, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("donors", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--code", help="project directory of the checkout to run (default: this one)")
    ap.add_argument("--objects", choices=["nuclei", "marker"], help="force ihc_positive_cells objects")
    ap.add_argument("--procs", type=int, default=6)
    a = ap.parse_args()
    code = Path(a.code).resolve() if a.code else Path(__file__).resolve().parents[1]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    with Pool(a.procs) as pool:
        for d, col, bad in pool.imap_unordered(run, [(code, a.out, d, a.objects) for d in a.donors]):
            print(d, col, "excluded:", bad, flush=True)


if __name__ == "__main__":
    main()
