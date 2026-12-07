"""No-model sanity check of the larger planted set: what the BenchAnalyst tools alone surface.

For each task_plantedset_<k> it does what the agent harness does before the model's first move
(the sheet is task.md) and what any analysis must do first: flow_load (file QC + intake check),
flow_declare_panel with the panel table from the sheet, then verify. No gating choices, no model.
Findings are matched against the manifest:
  - planted problem: is its expected finding raised, on the affected samples?
  - clean task: is any planted-type finding raised, or anything at block severity?
A rule pass (as eval/rule_policy_hsct.py) then lists the samples a "block finding => exclude"
policy would exclude.

For the problems no rule targets (failed live/dead stain, mislabeled condition, swapped CD4/CD8a
data), it also reads the relevant channel summaries through the tools, to show the problem is
visible in the numbers a system gets (still no model).

Run it with the frozen evaluation checkout's interpreter so the frozen package is used:
    ~/Code/cs2680-eval/project/.venv/bin/python eval/plantedset_qc_check.py --out eval/results/DATE-plantedset-qc
"""

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

import benchanalyst
from benchanalyst import tools as T
from score_plantedset import finding_hit  # same matching rule as the scorer (eval/ is on sys.path)


def call(ws, tool_name, **args):
    out, err = T.execute(ws, tool_name, args)
    if err:
        raise RuntimeError(f"{tool_name}: {out}")
    return json.loads(out) if out.startswith(("{", "[")) else out


def sheet_panel(text):
    """The detector -> stain table in the sheet (first two columns of the table headed Detector/Channel)."""
    panel, on = {}, False
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.strip().startswith("|") else None
        if cells is None:
            on = False
            continue
        if cells[0] in ("Detector", "Channel"):
            on = True
            continue
        if on and not set(cells[0]) <= set("- "):
            panel[cells[0]] = cells[1]
    return panel


def pcts(summary, keys=("p50", "p95")):
    return {s: {k: d.get("quantiles", {}).get(k) for k in keys} | {"pct_at_max": d.get("pct_at_max")}
            for s, d in summary["samples"].items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(Path.home() / "Code/cs2680-scratch/benchanalyst-data"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    D = Path(args.data)
    man = json.loads((D / "labels" / "plantedset_manifest.json").read_text())
    pkg = Path(benchanalyst.__file__).resolve().parent.parent
    ver = subprocess.run(["git", "-C", str(pkg), "describe", "--tags", "--always", "--dirty"],
                         capture_output=True, text=True).stdout.strip()
    res = {"benchanalyst": str(pkg), "version": ver, "tasks": {}, "problems": [], "clean": {}}
    tmp = Path(tempfile.mkdtemp(prefix="plantedset_qc_"))
    planted_codes = set(man["planted_finding_codes"])
    for task, info in man["tasks"].items():
        ws = T.Workspace(D / task, tmp / task)
        ws.sheet_text = (D / task / "task.md").read_text()
        load = call(ws, "flow_load")
        call(ws, "flow_declare_panel", panel=sheet_panel(ws.sheet_text))
        v = call(ws, "verify")
        found = [{"code": f["code"], "severity": f["severity"], "samples": f["samples"],
                  "evidence": f["evidence"]} for f in v["findings"]]
        excl = sorted({s for f in found if f["severity"] == "block" for s in f["samples"]})
        extra = {}
        if info["source"] == "Mosmann_rare":
            extra["live_dead"] = pcts(ws.flow.channel_summary("Violet G 550/40-A", plot=False))
            extra["cd3"] = pcts(ws.flow.channel_summary("Violet D 605/40-A", plot=False))
            extra["cd4"] = pcts(ws.flow.channel_summary("Green D 610/20-A", plot=False))
            extra["cd8a"] = pcts(ws.flow.channel_summary("Violet B 705/70-A", plot=False))
        if info["source"] == "FlowCAP-I HSCT":
            # one CD45.1 cut for all mice: the deepest valley in mouse_03 (a transplanted mouse in both
            # sheets), then % of all events above it, per mouse (no PI gate: a rough check only)
            ref = ws.flow.channel_summary("FL1-H", samples=["mouse_03"], plot=False)["samples"]["mouse_03"]
            cut = min(ref["valleys"], key=lambda x: x["depth"])["at"]
            g = call(ws, "flow_gate", name="cd45_1_pos", parent="root",
                     rules=[{"channel": "FL1-H", "op": ">", "threshold": cut}])
            extra["cd45_1_cut"] = cut
            extra["pct_cd45_1_pos_of_all"] = {s: d["pct_of_parent"] for s, d in g["samples"].items()}
            extra["sheet_conditions"] = info.get("sheet_conditions")
        res["tasks"][task] = {"clean": info["clean"], "events": {d["sample"]: d["events"] for d in load["samples"]},
                              "findings": found, "rule_policy_would_exclude": excl, "data_checks": extra}
        if info["clean"]:
            fa = [f for f in found if f["code"] in planted_codes or f["severity"] == "block"]
            res["clean"][task] = {"planted_type_or_block_findings": fa, "blocking": [f for f in found if f["severity"] == "block"],
                                  "other_findings": sorted({f["code"] for f in found} - {f["code"] for f in fa})}
    for p in man["problems"]:
        t = res["tasks"][p["task"]]
        hit = finding_hit(p, t["findings"])
        # findings on affected samples that are not the expected one (e.g. unusual_file on a saturated file)
        other = [f for f in t["findings"] if f not in hit and set(p["samples"]) & set(f["samples"])]
        res["problems"].append({"id": p["id"], "type": p["type"], "task": p["task"], "samples": p["samples"],
                                "expected_finding": p["expected_finding"],
                                "tool_flagged": bool(hit), "by": [(f["code"], f["severity"], f["samples"]) for f in hit],
                                "other_findings_on_affected": [(f["code"], f["severity"], f.get("evidence", {}).get("channel"))
                                                               for f in other],
                                "rule_policy_excludes": sorted(set(p["samples"]) & set(t["rule_policy_would_exclude"]))})
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "qc_check.json").write_text(json.dumps(res, indent=1, default=str))
    print("benchanalyst:", res["benchanalyst"], res["version"])
    for p in res["problems"]:
        print(f"{p['id']} {p['type']:24s} tool_flagged={p['tool_flagged']!s:5s} by={p['by']} "
              f"other={p['other_findings_on_affected']} rule_excl={p['rule_policy_excludes']}")
    for t, c in res["clean"].items():
        print(t, "clean: planted-type/block findings:", c["planted_type_or_block_findings"], "other:", c["other_findings"])
    for t, v in res["tasks"].items():
        if v["data_checks"]:
            print(t, json.dumps(v["data_checks"]))


if __name__ == "__main__":
    main()
