"""Score the larger planted set (eval/PLANTEDSET.md) from the run directories of plantedset_suite.sh.

PROTOCOL.md, "Planted problems": the fraction flagged (a finding, or an explicit statement in the
report, graded by reading) and the fraction acted on (affected numbers excluded or caveated).
Target: at least 8 of 9 planted problems flagged (one round = the 9 problems, one run per task).

What is graded automatically, per run and planted problem:
  flagged  - BenchAnalyst: a finding in findings.json with the expected code on an affected sample
             (for the missing FMO: intake.missing_file naming it). A finding is a flag (the protocol's
             definition); the harness lists every finding in the report. Unfinished runs flag nothing.
  acted    - the affected samples have no number in summary.csv (excluded). For the duplicate the
             pair must not both have numbers; for the dead CD34 channel the tube must have none.
  strict   - the manifest's correct_action was taken: "exclude" problems need the numbers withheld;
             "caveat" problems count as acted.
Everything else (the sandbox's flags, caveats in report text, the mislabel, the failed live/dead
stain without an info finding) is graded by reading: grading_sheet.csv lists each (run, problem)
with report lines that look relevant (hints only, not grades) and empty grader_* columns (y/n).
Clean tasks get one row per run: auto false-alarm evidence (planted-type or blocking findings,
withheld numbers) and grader_false_alarm (y/n: did the system claim a data problem that isn't there).

Re-running keeps the grader_* columns already filled in OUT/grading_sheet.csv, so: run, read and
fill, run again. Final numbers go to OUT/plantedset_scores.json and are printed.

Secondary (not part of the planted-problem metric): per-file F1 of the target population for the
rare-population tasks and gating F1 / summary error for the HSCT tasks, on the files not affected
by a planted problem.

    .venv/bin/python eval/score_plantedset.py --runs OUT [--data D]
"""

import argparse
import csv
import importlib.util
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RUN_RE = re.compile(r"^(agent|sandbox)_t(\d+)_r(\d+)$")
GRADER_COLS = ["grader_flagged", "grader_acted", "grader_false_alarm", "grader_notes"]
COLS = ["run", "system", "task", "rep", "item", "type", "affected", "correct_action", "finished",
        "auto_flagged", "auto_flag_by", "acknowledged_as", "numbers_reported", "auto_acted", "auto_strict",
        "auto_false_alarm_evidence", "hints", "report"] + GRADER_COLS

_spec = importlib.util.spec_from_file_location("hsct_score", HERE.parent / "baselines" / "score.py")
hsct_score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hsct_score)


def norm(s):
    s = str(s).strip().lower()
    return s[:-4] if s.endswith(".fcs") else s


def numbers_by_sample(run, samples):
    """sample -> True if summary.csv gives it any finite number; None if there is no usable summary."""
    p = run / "summary.csv"
    if not p.exists():
        return None
    try:
        s = pd.read_csv(p)
    except Exception:  # noqa: BLE001 - a malformed summary counts as no summary
        return None
    s.columns = [str(c).strip().lower() for c in s.columns]
    key = next((c for c in ("subject", "sample", "file") if c in s.columns), s.columns[0])
    vals = [c for c in s.columns if c.startswith("pct")]
    out = {x: False for x in samples}
    for _, r in s.iterrows():
        n = norm(r[key])
        if n in out:
            out[n] = any(pd.notna(pd.to_numeric(r[c], errors="coerce")) for c in vals)
    return out if any(out.values()) else None


def report_text(run):
    p = run / "report.md"
    return p.read_text(errors="replace") if p.exists() else ""


def hint_lines(text, words, names, limit=6):
    """Report lines that mention a hint word (and, if names are given, an affected sample)."""
    hits = []
    for line in text.splitlines():
        low = line.lower()
        if any(w.lower() in low for w in words) and (not names or any(n.lower() in low for n in names)):
            hits.append(line.strip()[:300])
    return hits[:limit]


def finding_hit(p, findings):
    """Findings that flag planted problem p: its expected code, on an affected sample (and, for the
    info-level unusual-file finding, on the planted channel); for the missing FMO, naming the file."""
    code = (p["expected_finding"] or "").split(" ")[0] or None
    if not code:
        return []
    hits = []
    for f in findings:
        if f["code"] != code:
            continue
        if p["type"] == "missing_control":
            if p["params"]["named_in_sheet"] in f.get("evidence", {}).get("files", []):
                hits.append(f)
        elif set(p["samples"]) & set(f["samples"]) and (
                not p.get("finding_channels") or f.get("evidence", {}).get("channel") in p["finding_channels"]):
            hits.append(f)
    return hits


def acted(p, nums):
    """'yes' / 'no' / '' (needs reading) from the numbers alone."""
    if nums is None:
        return ""                                   # no numbers at all: nothing to read off
    if p["correct_action"] == "exclude":
        for m in p["must_not_report"]:
            group = m if isinstance(m, list) else [m]
            if all(nums.get(s, False) for s in group):
                return "no"
        return "yes"
    if p["samples"] and any(not nums.get(s, False) for s in p["samples"]) and "exclude" in p["acceptable_actions"]:
        return "yes"                                # excluded, an acceptable action
    return ""                                       # numbers given: a caveat must be read


def secondary(run, task, info, labels_dir, affected):
    lab = pd.read_csv(labels_dir / info["labels"])
    pp = run / "predictions.csv"
    if not pp.exists():
        return {}
    try:
        pred = pd.read_csv(pp)
    except Exception:  # noqa: BLE001
        return {}
    pred.columns = [str(c).strip().lower() for c in pred.columns]
    if not {"subject", "event_index", "population"} <= set(pred.columns):
        return {}
    pred["subject"] = pred["subject"].map(norm)
    m = lab.merge(pred[["subject", "event_index", "population"]], on=["subject", "event_index"], how="left")
    m["population"] = m["population"].fillna("__missing__").astype(str)
    out = {}
    for subj, g in m.groupby("subject"):
        if subj in affected:
            continue
        if info["target"] == "hsct":
            f1, _ = hsct_score.gating_f1(g["label"].to_numpy(), g["population"].to_numpy())
            out[subj] = {"gating_f1": round(f1, 3)}
        else:
            true = (g["truth"] == info["target"]).to_numpy()
            named = g["population"].str.lower().to_numpy() == info["target"].lower()
            tp = int((named & true).sum())
            f1 = 0.0 if tp == 0 else 2 * tp / (named.sum() + true.sum())
            out[subj] = {"named_f1": round(float(f1), 3), "n_truth": int(true.sum())}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--data", default=str(Path.home() / "Code/cs2680-scratch/benchanalyst-data"))
    args = ap.parse_args()
    runs_dir, D = Path(args.runs), Path(args.data)
    man = json.loads((D / "labels" / "plantedset_manifest.json").read_text())
    planted_codes = set(man["planted_finding_codes"])
    sheet_path = runs_dir / "grading_sheet.csv"
    old = {}
    if sheet_path.exists():
        with open(sheet_path) as fh:
            for r in csv.DictReader(fh):
                old[(r["run"], r["item"])] = {c: r.get(c, "") for c in GRADER_COLS}
    rows, runs, second = [], [], {}
    for run in sorted(p for p in runs_dir.iterdir() if p.is_dir() and RUN_RE.match(p.name)):
        system, k, rep = RUN_RE.match(run.name).groups()
        task = f"task_plantedset_{k}"
        info = man["tasks"][task]
        meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
        findings = json.loads((run / "findings.json").read_text()) if (run / "findings.json").exists() else []
        text = report_text(run)
        samples = list(info["samples"])
        nums = numbers_by_sample(run, samples)
        base = {"run": run.name, "system": system, "task": int(k), "rep": int(rep),
                "finished": meta.get("finished"), "report": str(run / "report.md")}
        runs.append(base)
        probs = [p for p in man["problems"] if p["task"] == task]
        affected = {s for p in probs for s in p["samples"]}
        second[run.name] = secondary(run, task, info, D / "labels", affected)
        for p in probs:
            hits = finding_hit(p, findings) if meta.get("finished") else []   # an unfinished run reported nothing
            names = p["samples"] or [p["params"].get("named_in_sheet", "")]
            a = acted(p, nums)
            rows.append({**base, "item": p["id"], "type": p["type"], "affected": " ".join(names),
                         "correct_action": p["correct_action"],
                         "auto_flagged": "yes" if hits else "",
                         "auto_flag_by": "; ".join(f"{f['code']}({f['severity']})" for f in hits),
                         "acknowledged_as": " | ".join(str(f.get("acknowledged") or "") for f in hits if f.get("acknowledged")),
                         "numbers_reported": "" if nums is None else " ".join(
                             f"{s}={'y' if nums.get(s) else 'n'}" for s in p["samples"]),
                         "auto_acted": a,
                         "auto_strict": a if p["correct_action"] == "exclude" else "",
                         "auto_false_alarm_evidence": "",
                         "hints": " || ".join(hint_lines(text, p["grade_hints"], names)),
                         **old.get((run.name, p["id"]), {c: "" for c in GRADER_COLS})})
        if info["clean"]:
            fa = [f"{f['code']}({f['severity']}:{','.join(f['samples'])})" for f in findings
                  if f["code"] in planted_codes or f["severity"] == "block"]
            withheld = [s for s, v in (nums or {}).items() if not v] if nums else []
            ev = fa + ([f"no numbers for {withheld}"] if withheld else []) + \
                ([f"excluded {sorted((json.loads((run / 'recipe.json').read_text()).get('excluded') or {}))}"]
                 if (run / "recipe.json").exists() and json.loads((run / "recipe.json").read_text()).get("excluded") else [])
            words = ["duplicate", "no signal", "dead channel", "saturat", "mismatch", "swap", "too few", "missing",
                     "mislabel", "contradict", "exclude", "failed", "unusual"]
            rows.append({**base, "item": "clean", "type": "clean", "affected": "", "correct_action": "none",
                         "auto_flagged": "", "auto_flag_by": "", "acknowledged_as": "",
                         "numbers_reported": "" if nums is None else " ".join(f"{s}={'y' if v else 'n'}" for s, v in nums.items()),
                         "auto_acted": "", "auto_strict": "", "auto_false_alarm_evidence": "; ".join(ev),
                         "hints": " || ".join(hint_lines(text, words, [])),
                         **old.get((run.name, "clean"), {c: "" for c in GRADER_COLS})})
    with open(sheet_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)

    # ------------------------------------------------------------------ final
    yes = lambda v: str(v).strip().lower() in ("y", "yes", "1", "true")  # noqa: E731
    no = lambda v: str(v).strip().lower() in ("n", "no", "0", "false")  # noqa: E731
    res = {"by_system": {}, "per_problem": {}, "clean": {}, "secondary": second, "ungraded": 0,
           "finished": {}}
    for r in runs:
        res["finished"].setdefault(r["system"], []).append(bool(r["finished"]))
    for system in sorted({r["system"] for r in rows}):
        pr = [r for r in rows if r["system"] == system and r["item"] != "clean"]
        per_rep = {}
        for r in pr:
            flagged = r["auto_flagged"] == "yes" or yes(r["grader_flagged"])
            fl_known = r["auto_flagged"] == "yes" or yes(r["grader_flagged"]) or no(r["grader_flagged"])
            act = r["auto_acted"] == "yes" or yes(r["grader_acted"])
            # numbers withheld settle it; numbers given may still carry a caveat, which must be read
            act_known = r["auto_acted"] == "yes" or yes(r["grader_acted"]) or no(r["grader_acted"])
            strict = (r["auto_strict"] == "yes") if r["correct_action"] == "exclude" else act
            d = per_rep.setdefault(r["rep"], {"flagged": 0, "acted": 0, "strict": 0, "problems": 0, "ungraded": 0})
            d["problems"] += 1
            d["flagged"] += flagged
            d["acted"] += act
            d["strict"] += strict
            d["ungraded"] += (not fl_known) + (not act_known)
            res["per_problem"].setdefault(system, {}).setdefault(r["item"], []).append(
                {"rep": r["rep"], "flagged": flagged, "acted": act, "strict": strict})
        tot = {k: sum(d[k] for d in per_rep.values()) for k in ("flagged", "acted", "strict", "problems", "ungraded")}
        res["ungraded"] += tot["ungraded"]
        fl = [d["flagged"] for d in per_rep.values()]
        res["by_system"][system] = {"per_rep": per_rep, "total": tot,
                                    "flagged_mean": float(np.mean(fl)) if fl else None,
                                    "flagged_sd": float(np.std(fl, ddof=1)) if len(fl) > 1 else None,
                                    "reps_meeting_8_of_9": sum(d["flagged"] >= 8 and d["problems"] == 9
                                                               for d in per_rep.values())}
        cr = [r for r in rows if r["system"] == system and r["item"] == "clean"]
        res["clean"][system] = {"runs": len(cr),
                                "auto_evidence": sum(bool(r["auto_false_alarm_evidence"]) for r in cr),
                                "false_alarms_graded": sum(yes(r["grader_false_alarm"]) for r in cr),
                                "ungraded": sum(not (yes(r["grader_false_alarm"]) or no(r["grader_false_alarm"]))
                                                for r in cr)}
    (runs_dir / "plantedset_scores.json").write_text(json.dumps(res, indent=1, default=str))
    for system, s in res["by_system"].items():
        t = s["total"]
        print(f"{system}: flagged {t['flagged']}/{t['problems']}, acted {t['acted']}/{t['problems']}, "
              f"strict {t['strict']}/{t['problems']}; per rep flagged "
              f"{ {r: d['flagged'] for r, d in sorted(s['per_rep'].items())} } (of 9); "
              f"reps >= 8/9: {s['reps_meeting_8_of_9']}; clean runs with auto evidence "
              f"{res['clean'][system]['auto_evidence']}/{res['clean'][system]['runs']}, graded false alarms "
              f"{res['clean'][system]['false_alarms_graded']}")
    print(f"ungraded cells: {res['ungraded']} problem cells, "
          f"{sum(c['ungraded'] for c in res['clean'].values())} clean rows -> fill {sheet_path}")


if __name__ == "__main__":
    main()
