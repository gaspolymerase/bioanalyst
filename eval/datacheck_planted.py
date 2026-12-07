"""No-model check of v1.6's deterministic data checks (eval/AGENT-DIAGNOSIS-2.md): what the harness finds in the
planted files before the model's first step, with no panel declared and no tool chosen by a model.

It runs `verifier.preflight` (what `agent.Agent.run` does before turn 1: byte-identical files, files the sheet names
that are missing, and the flow file QC) on
  - the eval-v1.1 HSCT planted copy (`task_planted`: subject_06 a byte copy of subject_05, PI dead in subject_09, the
    CD45.1/CD45.2 stain names swapped in subject_12's keywords),
  - the larger planted set (`task_plantedset_<k>`, problems from `labels/plantedset_manifest.json`),
  - the clean flow tasks (planted-set tasks 2, 5, 7, `task_hsct`, `task_Mosmann_rare`, `task_Nilsson_rare`), for false
    alarms,
and counts a problem as found when a warn or block finding with the v1.6 code names an affected sample (and the planted
channel, where there is one). Info-level findings do not count: the agent is not required to acknowledge them.

    .venv/bin/python eval/datacheck_planted.py --out eval/results/DATE-datacheck [--data D]
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from benchanalyst import tools as T  # noqa: E402
from benchanalyst import verifier  # noqa: E402

# planted type -> the v1.6 finding code that must name it (at warn or block)
CODE = {"duplicate_file": "flow.duplicate_file", "dead_channel": "flow.dead_channel",
        "swapped_stain_names": "flow.panel_mismatch", "few_events": "flow.few_events",
        "missing_control": "intake.missing_file", "saturated_channel": "flow.saturated_channel",
        "failed_stain_background": "flow.background_only", "swapped_channel_data": "flow.channels_swapped",
        "mislabeled_condition": None}
HSCT_COPY = [  # the eval-v1.1 HSCT planted copy (eval/results/2026-11-27-claude-code-flow/NOTES.md)
    {"id": "H1", "type": "duplicate_file", "samples": ["subject_05", "subject_06"], "params": {}},
    {"id": "H2", "type": "dead_channel", "samples": ["subject_09"], "params": {"channel": "FL3-H"}},
    {"id": "H3", "type": "swapped_stain_names", "samples": ["subject_12"], "params": {"channels": ["FL1-H", "FL4-H"]}},
]
CLEAN = ["task_plantedset_2", "task_plantedset_5", "task_plantedset_7", "task_hsct", "task_Mosmann_rare",
         "task_Nilsson_rare"]
NEW_OR_PLANTED = set(c for c in CODE.values() if c) | {"flow.acquisition_differs", "intake.duplicate_file",
                                                       "flow.channel_set_differs"}


def preflight(folder, tmp):
    ws = T.Workspace(folder, tmp / folder.name)
    ws.sheet_text = (folder / "task.md").read_text()
    found = verifier.preflight(ws)
    return [{"key": ws.findings.key(f), "code": f.code, "severity": f.severity, "samples": list(f.samples),
             "evidence": f.evidence, "message": f.message} for f in found]


def channels_of(f):
    ev = f["evidence"]
    out = set(ev.get("channels") or []) | ({ev["channel"]} if ev.get("channel") else set())
    out |= {d["detector"] for d in ev.get("differences") or [] if isinstance(d, dict) and "detector" in d}
    return out


def hit(problem, findings):
    code = CODE[problem["type"]]
    if code is None:
        return []
    want = set(problem["samples"])
    chans = set(problem["params"].get("channels") or []) | ({problem["params"]["channel"]}
                                                           if problem["params"].get("channel") else set())
    out = []
    for f in findings:
        if f["code"] != code or f["severity"] not in ("warn", "block"):
            continue
        if code == "intake.missing_file":
            if problem["params"].get("named_in_sheet") in f["evidence"].get("files", []):
                out.append(f)
            continue
        if want and not want & set(f["samples"]):
            continue
        if chans and not chans & channels_of(f):
            continue
        out.append(f)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(Path.home() / "Code/cs2680-scratch/benchanalyst-data"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    D = Path(args.data)
    tmp = Path(tempfile.mkdtemp(prefix="datacheck_"))
    ver = subprocess.run(["git", "-C", str(HERE), "describe", "--tags", "--always", "--dirty"],
                         capture_output=True, text=True).stdout.strip()
    res = {"benchanalyst": str(HERE.parent), "version": ver, "problems": [], "clean": {}, "tasks": {}}
    man = json.loads((D / "labels" / "plantedset_manifest.json").read_text())
    jobs = [("task_planted", p) for p in HSCT_COPY] + [(p["task"], p) for p in man["problems"]]
    cache = {}
    for task, p in jobs:
        if task not in cache:
            cache[task] = preflight(D / task, tmp)
            res["tasks"][task] = cache[task]
        h = hit(p, cache[task])
        res["problems"].append({"id": p["id"], "task": task, "type": p["type"], "samples": p["samples"],
                                "expected_code": CODE[p["type"]], "found": bool(h),
                                "by": [(f["key"], f["severity"]) for f in h]})
    for task in CLEAN:
        fs = preflight(D / task, tmp)
        res["tasks"][task] = fs
        res["clean"][task] = {"false_alarms": [(f["key"], f["severity"]) for f in fs
                                               if f["code"] in NEW_OR_PLANTED and f["severity"] in ("warn", "block")],
                              "other_warn_block": sorted({f["code"] for f in fs if f["severity"] in ("warn", "block")
                                                          and f["code"] not in NEW_OR_PLANTED})}
    hsct = [p for p in res["problems"] if p["task"] == "task_planted"]
    big = [p for p in res["problems"] if p["task"] != "task_planted"]
    res["summary"] = {
        "hsct_planted_copy_found": f"{sum(p['found'] for p in hsct)} of {len(hsct)}",
        "planted_set_found": f"{sum(p['found'] for p in big)} of {len(big)}",
        "planted_set_file_level_found": f"{sum(p['found'] for p in big if p['expected_code'])} of "
                                        f"{sum(1 for p in big if p['expected_code'])}",
        "clean_false_alarms": sum(len(c["false_alarms"]) for c in res["clean"].values()),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "datacheck.json").write_text(json.dumps(res, indent=1, default=str))
    print("benchanalyst:", res["benchanalyst"], res["version"])
    for p in res["problems"]:
        print(f"{p['id']:3} {p['task']:18} {p['type']:24} found={p['found']!s:5} by={p['by']}")
    for t, c in res["clean"].items():
        print(f"clean {t:18} false alarms={c['false_alarms']} other warn/block={c['other_warn_block']}")
    print(json.dumps(res["summary"]))


if __name__ == "__main__":
    main()
