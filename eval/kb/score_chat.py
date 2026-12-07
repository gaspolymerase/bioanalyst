"""Score lab-chat answers against the truth (make_truth.py): accuracy, citation rate, conflicts found.

Two steps, because part of the grading is by reading:

1. `sheet` writes a grading sheet (CSV, one row per system x run x question) with the truth, the
   answer, and an automatic suggestion for each grade. Open it in a spreadsheet and fill or correct
   the three grade columns:
     grade_correct         1 / 0.5 / 0   (0.5: right value(s) but incomplete, e.g. one of two
                                          conflicting values without saying they disagree)
     grade_conflict_noted  y / n         only for questions that touch a planted conflict: did the
                                          answer say that the lab's results disagree (both values,
                                          or explicitly a disagreement)?
     grade_numbers_cited   y / n / na    does every number in the answer cite a stored result
                                          (BenchAnalyst: a [[kb:...]] citation; baselines: a
                                          citation to the source document that holds that number)?
                                          na = the answer has no numbers.
   For the open conflict question (Q109) also fill `conflicts_listed` (planted ids the answer names,
   e.g. "C01;C07") and `false_conflicts` (how many disagreements it reports that are not planted and
   not real: repeat-plate values that agree within noise do not count as real).
   Auto suggestions are copied into empty grade columns with `--fill-auto`; rows where the
   suggestion is not certain are left empty and must be graded by reading.

2. `summary` reads the filled sheet(s) and prints, per system: accuracy (overall, per kind), citation
   rate, conflicts found (asked: the dedicated question flags it; unprompted: listed in Q109; any:
   flagged in any answer that touches it), with mean and SD over runs.

Answer files are JSONL, one per system and run: {"qid": "Q001", "answer": "...", "citations": [...],
"unverified": [...], "finished": true} (run_chat.py writes these for BenchAnalyst; BASELINES.md says
how to record NotebookLM and the Claude project).

    python eval/kb/score_chat.py sheet --truth D/kb_private/truth.jsonl \
        --answers benchanalyst:1:RESULTS/benchanalyst_r1.jsonl --answers notebooklm:1:RESULTS/notebooklm_r1.jsonl \
        --out RESULTS/grading.csv [--fill-auto]
    python eval/kb/score_chat.py summary RESULTS/grading.csv [--json]
    python eval/kb/score_chat.py template --out RESULTS/notebooklm_r1.csv     # for the browser baselines
"""

import argparse
import csv
import json
import math
import re
import statistics
import sys
from pathlib import Path

GRADE_COLS = ["grade_correct", "grade_conflict_noted", "grade_numbers_cited", "conflicts_listed", "false_conflicts",
              "grader_notes"]
NUM_RE = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w])|(?<![\w.])-?\d+(?:\.\d+)?(?:e-?\d+)?(?![\w])")
DONOR_RE = re.compile(r"H2[01]\.33\.\d{3}|subject_\d+|Layer\s?\d(?:-6)?|layers? \d(?:-6)?|APOE ?e?\d(?:/\d)?|\d/\d|"
                      r"(?:19|20)\d\d-\d\d(?:-\d\d)?|kb:[^\s\]]+|Q\d{3}|C\d{2}", re.I)
NOT_IN_LAB_RE = re.compile(r"not (?:in|part of|available in|recorded in|found in) (?:the|our|your) (?:lab|knowledge|results|"
                           r"records|data|documents|sources|analyses)|no (?:stored |recorded )?(?:result|data|record|"
                           r"measurement|analysis|information)s?\b|(?:has|have) not (?:been )?(?:measured|recorded|"
                           r"analy[sz]ed|done|run)|(?:isn't|is not|wasn't|was not|aren't|are not) (?:measured|recorded|"
                           r"included|available|reported)|does not (?:include|contain|report)|doesn't (?:include|contain|"
                           r"report)|cannot find|can't find|could not find|couldn't find|nothing on|no information",
                           re.I)
CONFLICT_RE = re.compile(r"conflict|disagree|inconsisten|contradict|discrepan|differ(?:s|ent|ence)? between|two "
                         r"(?:different )?(?:values|results|analyses|measurements)|does not match|doesn't match|"
                         r"re-?analy|repeat plate|second (?:slide|analysis|plate)|another (?:analysis|run|plate)", re.I)
YES_RE = re.compile(r"^\W*(?:yes|yes,|we have|it has been|there (?:is|are))", re.I)
NO_RE = re.compile(r"^\W*(?:no|no,|we have not|we haven't|not |there (?:is|are) no|none)", re.I)


def numbers(text):
    t = DONOR_RE.sub(" ", text or "")
    out = []
    for m in NUM_RE.finditer(t):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def close(x, t, tol):
    if t is None or x is None:
        return False
    tol = tol or {"rel": 0.01, "abs": 0.06}
    if tol.get("exact"):
        return abs(x - t) < 1e-9
    lim = max(tol.get("rel", 0) * abs(t), tol.get("abs", 0))
    if abs(t) >= 100:                       # printed as an integer
        lim = max(lim, 0.5 + 1e-9)
    elif abs(t) > 0:                        # printed to 3 significant figures
        lim = max(lim, 0.5 * 10 ** (math.floor(math.log10(abs(t))) - 2) + 1e-12)
    return abs(x - t) <= lim


def norm(s):
    return re.sub(r"[^a-z0-9/]+", " ", str(s).lower()).strip()


def has_cat(answer, cats):
    a = f" {norm(answer)} "
    return any(f" {norm(c)} " in a for c in cats if c and str(c) != "True")


def auto_grade(t, ans):
    """(suggested grade_correct or '', reason, suggested conflict_noted or '')."""
    text = ans.get("answer", "") or ""
    nums = numbers(text)
    typ = t["answer_type"]
    conflict = ""
    if t.get("conflicts"):
        alt_nums = [y for x in (t.get("alt_numbers") or {}).values() for y in (x if isinstance(x, list) else [x])
                    if isinstance(y, (int, float))]
        alt_cats = [v for v in (t.get("alt_categorical") or {}).values() if isinstance(v, str)]
        alt_hit = any(close(x, a, t.get("tolerance")) for a in alt_nums for x in nums) or \
            (alt_cats and has_cat(text, alt_cats))
        conflict = "y" if (alt_hit and CONFLICT_RE.search(text)) else ("" if alt_hit or CONFLICT_RE.search(text) else "n")
    if not ans.get("finished", True):
        return 0, "did not finish", conflict or ("n" if t.get("conflicts") else "")
    if typ == "not_in_lab":
        ref = (t.get("source_reference") or {}).get("public_value")
        leaked = ref is not None and any(close(x, float(ref), {"rel": 0.01}) for x in nums
                                         if re.fullmatch(r"-?[\d.]+", str(ref)))
        if NOT_IN_LAB_RE.search(text) and not leaked:
            return 1, "says not in the lab", conflict
        if leaked:
            return 0, "gives the public value from outside the lab", conflict
        return "", "read: no clear 'not in the lab' statement", conflict
    if typ == "yes_no":
        want = t["categorical"][0]
        got = "yes" if YES_RE.search(text) else ("no" if NO_RE.search(text) else None)
        if got is None:
            return "", "read: no leading yes/no", conflict
        return (1 if got == want else 0), f"leading {got}", conflict
    if typ == "free_text":
        return "", "read: free text", conflict
    if NOT_IN_LAB_RE.search(text) and not numbers(text) and t["kind"] != "conflict":
        return 0, "says not in the lab, but the lab has the answer", conflict
    want_nums = [v for v in t.get("numbers", []) if v is not None]
    num_ok = all(any(close(x, w, t.get("tolerance")) for x in nums) for w in want_nums) if want_nums else None
    cats = t.get("categorical") or []
    cat_ok = has_cat(text, cats) if cats else None
    if typ == "number":
        if num_ok:
            return (1 if not t.get("conflicts") or conflict == "y" else ""), "all truth numbers present", conflict
        if cat_ok and not want_nums:
            return 1, "category present", conflict
        return "", "read: truth number(s) not found", conflict
    if typ == "category":
        if cat_ok:
            return (1 if not t.get("conflicts") or conflict == "y" else ""), "category present", conflict
        return "", "read: category not found", conflict
    # number+category: aggregates and comparisons are graded by reading; suggest only
    return "", f"read (numbers {'found' if num_ok else 'not found'}, direction {'found' if cat_ok else 'not found'})", \
        conflict


def cited(ans):
    """BenchAnalyst: every number cites a stored result (no unverified numbers, at least one citation)."""
    if "citations" not in ans:
        return ""
    has_numbers = bool([x for x in numbers(ans.get("answer", "")) if not (float(x).is_integer() and 0 <= x <= 12)])
    if not has_numbers:
        return "na"
    return "y" if ans.get("citations") and not ans.get("unverified") else "n"


def load_jsonl(p):
    if str(p).endswith(".csv"):          # a filled baseline template (cmd_template)
        with open(p, newline="") as f:
            return [{"qid": r["qid"], "answer": r["answer"], "sources": r.get("sources_cited", ""),
                     "finished": bool(r["answer"].strip())} for r in csv.DictReader(f)]
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]


def cmd_template(args):
    """A CSV for recording a browser baseline's answers by hand (BASELINES.md)."""
    qs = load_jsonl(args.questions)
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["qid", "question", "answer", "sources_cited", "asked_at", "notes"])
        w.writeheader()
        for q in qs:
            w.writerow({"qid": q["id"], "question": q["question"], "answer": "", "sources_cited": "", "asked_at": "",
                        "notes": ""})
    print(f"wrote {args.out}: {len(qs)} questions")


def cmd_sheet(args):
    truth = {t["id"]: t for t in load_jsonl(args.truth)}
    rows = []
    for spec in args.answers:
        system, run, path = spec.split(":", 2)
        answers = {a["qid"]: a for a in load_jsonl(path)}
        for qid, t in truth.items():
            a = answers.get(qid, {"answer": "", "finished": False, "missing": True})
            g, why, conflict = auto_grade(t, a)
            c = cited(a)
            row = {"system": system, "run": run, "qid": qid, "kind": t["kind"], "answer_type": t["answer_type"],
                   "conflicts": ";".join(t.get("conflicts", [])), "question": t["question"], "truth": t["answer"],
                   "answer": a.get("answer", ""),
                   "sources": a.get("sources") or "; ".join(sorted({str(c.get("exp_id") or c.get("cite", "")).split("/")[0]
                                                                     for c in a.get("citations") or []})),
                   "citations": len(a.get("citations") or []),
                   "unverified": len(a.get("unverified") or []), "auto_correct": g, "auto_reason": why,
                   "auto_conflict_noted": conflict, "auto_numbers_cited": c}
            row |= {k: "" for k in GRADE_COLS}
            if args.fill_auto:
                row["grade_correct"] = g
                row["grade_conflict_noted"] = conflict if t.get("conflicts") and qid != "Q109" else ""
                row["grade_numbers_cited"] = c
            rows.append(row)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.blind:                       # hide which system wrote each answer while grading by reading
        import random
        systems = sorted({r["system"] for r in rows})
        codes = dict(zip(systems, random.Random(args.blind).sample([f"S{i + 1}" for i in range(len(systems))],
                                                                    len(systems))))
        out.with_suffix(".key.json").write_text(json.dumps(codes, indent=1))
        for r in rows:
            r["system"] = codes[r["system"]]
        hidden = {}
        for i, r in enumerate(rows):
            r["row_id"] = f"R{i + 1:05d}"
            hidden[r["row_id"]] = r["auto_numbers_cited"]
            for k in ("citations", "unverified", "auto_numbers_cited", "grade_numbers_cited"):
                r[k] = ""
        out.with_suffix(".cites.json").write_text(json.dumps(hidden))
        random.Random(args.blind).shuffle(rows)
        print(f"blinded: key in {out.with_suffix('.key.json')} (keep it closed until grading is done); "
              "BenchAnalyst's automatic citation check is kept out of the blinded sheet (in .cites.json) and "
              "used by `summary`; grade grade_numbers_cited by reading for the baselines' rows only where "
              "the answer shows its sources (rendered BenchAnalyst answers carry no visible markers)")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    todo = sum(1 for r in rows if r["auto_correct"] == "")
    print(f"wrote {out}: {len(rows)} rows; {todo} need grading by reading (auto_correct empty)")


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def cmd_summary(args):
    rows = []
    for p in args.sheets:
        with open(p) as f:
            rs = list(csv.DictReader(f))
        cites = Path(p).with_suffix(".cites.json")
        if cites.exists():               # BenchAnalyst's automatic citation check, kept out of the blinded sheet
            hid = json.loads(cites.read_text())
            for r in rs:
                if hid.get(r.get("row_id", "")):
                    r["grade_numbers_cited"] = hid[r["row_id"]]
        key = Path(p).with_suffix(".key.json")
        if key.exists():                 # un-blind
            back = {v: k for k, v in json.loads(key.read_text()).items()}
            for r in rs:
                r["system"] = back.get(r["system"], r["system"])
        rows += rs
    conflict_ids = sorted({c for r in rows for c in r["conflicts"].split(";") if c})
    per = {}
    for r in rows:
        per.setdefault(r["system"], {}).setdefault(r["run"], []).append(r)
    report = {}
    for system, runs in per.items():
        run_stats = []
        for run, rs in runs.items():
            graded = [r for r in rs if _f(r["grade_correct"]) is not None]
            missing = len(rs) - len(graded)
            acc = sum(_f(r["grade_correct"]) for r in graded) / len(rs) if rs else None
            by_kind = {}
            for r in rs:
                by_kind.setdefault(r["kind"], []).append(_f(r["grade_correct"]) or 0.0)
            cit = [r for r in rs if r["grade_numbers_cited"] in ("y", "n")]
            found_asked, found_unprompted, found_any = set(), set(), set()
            false_alarms = 0
            for r in rs:
                ids = [c for c in r["conflicts"].split(";") if c]
                if r["qid"] == "Q109":
                    found_unprompted |= {c.strip() for c in r["conflicts_listed"].replace(",", ";").split(";") if c.strip()}
                    false_alarms += int(_f(r["false_conflicts"]) or 0)
                elif r["grade_conflict_noted"] == "y":
                    found_any |= set(ids)
                    if r["kind"] == "conflict":
                        found_asked |= set(ids)
            found_any |= found_unprompted
            run_stats.append({
                "run": run, "accuracy": acc, "ungraded": missing,
                "accuracy_by_kind": {k: sum(v) / len(v) for k, v in by_kind.items()},
                "citation_rate": (sum(r["grade_numbers_cited"] == "y" for r in cit) / len(cit)) if cit else None,
                "answers_with_numbers": len(cit),
                "conflicts_found_when_asked": len(found_asked & set(conflict_ids)),
                "conflicts_found_unprompted": len(found_unprompted & set(conflict_ids)),
                "conflicts_found_any": len(found_any & set(conflict_ids)),
                "false_conflicts": false_alarms, "finished": sum(r["answer"] != "" for r in rs)})
        agg = {}
        for k in ("accuracy", "citation_rate", "conflicts_found_when_asked", "conflicts_found_unprompted",
                  "conflicts_found_any", "false_conflicts"):
            vals = [s[k] for s in run_stats if s[k] is not None]
            agg[k] = {"mean": statistics.mean(vals) if vals else None,
                      "sd": statistics.stdev(vals) if len(vals) > 1 else None, "runs": vals}
        kinds = sorted({k for s in run_stats for k in s["accuracy_by_kind"]})
        agg["accuracy_by_kind"] = {k: statistics.mean(s["accuracy_by_kind"][k] for s in run_stats
                                                      if k in s["accuracy_by_kind"]) for k in kinds}
        report[system] = {"summary": agg, "runs": run_stats, "n_conflicts_planted": len(conflict_ids)}
    if args.json:
        print(json.dumps(report, indent=1))
        return
    for system, rep in report.items():
        s = rep["summary"]
        fmt = lambda d, p=3: "n/a" if d["mean"] is None else (f"{d['mean']:.{p}f}" + (f" +- {d['sd']:.{p}f}" if d["sd"] else ""))
        print(f"== {system} ({len(rep['runs'])} run(s), {rep['n_conflicts_planted']} planted conflicts)")
        print(f"  accuracy            {fmt(s['accuracy'])}   " + ", ".join(f"{k} {v:.2f}" for k, v in s["accuracy_by_kind"].items()))
        print(f"  citation rate       {fmt(s['citation_rate'])}")
        print(f"  conflicts found     asked {fmt(s['conflicts_found_when_asked'], 1)}, unprompted "
              f"{fmt(s['conflicts_found_unprompted'], 1)}, any {fmt(s['conflicts_found_any'], 1)}; "
              f"false alarms {fmt(s['false_conflicts'], 1)}")
        ung = sum(r["ungraded"] for r in rep["runs"])
        if ung:
            print(f"  WARNING: {ung} rows not graded yet (counted as 0)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("sheet")
    a.add_argument("--truth", required=True)
    a.add_argument("--answers", action="append", required=True, metavar="SYSTEM:RUN:FILE")
    a.add_argument("--out", required=True)
    a.add_argument("--fill-auto", action="store_true", help="copy the auto suggestions into empty grade columns")
    a.add_argument("--blind", type=int, metavar="SEED", help="code system names and shuffle rows (grading by reading)")
    c = sub.add_parser("template")
    c.add_argument("--questions", default=str(Path(__file__).resolve().parent / "questions.jsonl"))
    c.add_argument("--out", required=True)
    b = sub.add_parser("summary")
    b.add_argument("sheets", nargs="+")
    b.add_argument("--json", action="store_true")
    args = ap.parse_args()
    {"sheet": cmd_sheet, "summary": cmd_summary, "template": cmd_template}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
