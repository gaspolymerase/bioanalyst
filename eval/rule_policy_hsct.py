"""A fixed, rule-based policy driving the BenchAnalyst tools on the HSCT task: no model.

This exercises the whole tool path (intake, panel check, gating, metrics,
outputs, verifier, citation-checked report) on real files, and gives the
"panel knowledge + fixed rules" point between the panel-blind fixed pipeline
and the agent. Rules, all generic:
  dead  = PI above the point where the PI density falls below 10% of its main peak
  live  = root minus dead
  donor = CD45.1 above / CD45.2 below their deepest valleys; host the reverse
  Mac1+ = Ly65/Mac1 above its deepest valley within each of donor and host
Files hit by a block finding are excluded.

    python eval/rule_policy_hsct.py --task DATA/task_hsct --out RUN [--labels L]
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from benchanalyst import tools as T  # noqa: E402

PANEL = {"FL1-H": "CD45.1 FITC", "FL2-H": "Ly65/Mac1 PE", "FL3-H": "PI", "FL4-H": "CD45.2 APC"}


def call(ws, tool_name, **args):
    out, err = T.execute(ws, tool_name, args)
    if err:
        raise RuntimeError(f"{tool_name}: {out}")
    return json.loads(out) if out.startswith(("{", "[")) else out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--labels")
    args = ap.parse_args()
    ws = T.Workspace(args.task, args.out)
    ws.sheet_text = call(ws, "read_file", name="task.md")
    call(ws, "flow_load")
    call(ws, "flow_declare_panel", panel=PANEL)
    pi = call(ws, "flow_channel_summary", channel="PI")
    th = {}
    for s, d in pi["samples"].items():
        t = d.get("right_tail_of_main_peak", {}).get("falls_below_10pct")
        th[s] = t["at"] if t else d["max"]
    call(ws, "flow_gate", name="dead", parent="root", rules=[{"channel": "PI", "op": ">", "threshold": th}])
    call(ws, "flow_combine", name="live", include=["root"], exclude=["dead"])
    call(ws, "flow_gate", name="donor", parent="live", rules=[
        {"channel": "CD45.1", "op": ">", "threshold": "auto"}, {"channel": "CD45.2", "op": "<", "threshold": "auto"}])
    call(ws, "flow_gate", name="host", parent="live", rules=[
        {"channel": "CD45.1", "op": "<", "threshold": "auto"}, {"channel": "CD45.2", "op": ">", "threshold": "auto"}])
    mac1 = {}
    for parent in ("donor", "host"):
        d = call(ws, "flow_channel_summary", channel="Mac1", parent=parent)
        for s, x in d["samples"].items():
            v = [v for v in x.get("valleys", []) if v["depth"] < 0.5]
            mac1.setdefault(parent, {})[s] = min(v, key=lambda v: v["depth"])["at"] if v else \
                x.get("right_tail_of_main_peak", {}).get("falls_below_2pct", {}).get("at", x["max"])
        call(ws, "flow_gate", name=f"{parent}_mac1pos", parent=parent,
             rules=[{"channel": "Mac1", "op": ">", "threshold": mac1[parent]}])
        call(ws, "flow_gate", name=f"{parent}_mac1neg", parent=parent,
             rules=[{"channel": "Mac1", "op": "<", "threshold": mac1[parent]}])
    call(ws, "flow_metric", name="pct_donor_of_live", numerator="donor", denominator="live")
    call(ws, "flow_metric", name="pct_mac1_of_donor", numerator="donor_mac1pos", denominator="donor")
    call(ws, "flow_metric", name="pct_mac1_of_host", numerator="host_mac1pos", denominator="host")
    v = call(ws, "verify")
    for f in v["findings"]:
        if f["severity"] == "block":
            call(ws, "exclude_samples", samples=f["samples"], reason=f["code"])
    for f in call(ws, "verify")["open_findings"]:
        call(ws, "acknowledge", key=f["key"], handling="listed in the report; affected samples "
             + ("excluded" if any(s in ws.excluded for s in f["key"].split(":")[1].split(",")) else "kept with a caveat"))
    call(ws, "write_metrics_csv", filename="summary.csv", columns={
        "pct_donor_of_live": "pct_donor_of_live", "pct_mac1_of_donor": "pct_mac1_of_donor",
        "pct_mac1_of_host": "pct_mac1_of_host"})
    call(ws, "flow_write_assignments", filename="predictions.csv",
         populations=["dead", "donor_mac1pos", "donor_mac1neg", "host_mac1pos", "host_mac1neg"], unassigned="other")
    lines = ["Dead cells were gated on PI where its density falls off to the right of the main peak; "
             "donor (CD45.1+CD45.2-) and host (CD45.1-CD45.2+) cells were split at density valleys "
             "within live cells, and Mac1+ cells within each.", "", "| mouse | donor % of live | Mac1+ % of donor | Mac1+ % of host |",
             "| --- | --- | --- | --- |"]
    for s in ws.flow.samples:
        if s in ws.excluded:
            lines.append(f"| {s} | excluded | excluded | excluded |")
        else:
            lines.append(f"| {s} | [[flow/metric/pct_donor_of_live/{s}]] | [[flow/metric/pct_mac1_of_donor/{s}]] "
                         f"| [[flow/metric/pct_mac1_of_host/{s}]] |")
    res = call(ws, "finish", report="\n".join(lines))
    print(json.dumps({"finish": res, "excluded": ws.excluded}, indent=1))
    if args.labels:
        out = subprocess.run([sys.executable, str(HERE.parent / "baselines" / "score.py"), "--labels",
                              args.labels, "--run", args.out], capture_output=True, text=True)
        s = json.loads(out.stdout)
        (Path(args.out) / "score.json").write_text(json.dumps(s, indent=1))
        print(json.dumps({"gating_f1": s["mean_gating_f1"], "summary_mae_pp": s["summary_mae_pp"],
                          "by_subject": {k: {kk: vv for kk, vv in v.items() if kk != "f1_by_expert_pop"}
                                         for k, v in s["subjects"].items()}}, indent=1))


if __name__ == "__main__":
    main()
