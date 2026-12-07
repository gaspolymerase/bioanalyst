"""Every analysis benchmarked against another system, as one scorecard: rows = analysis and metric, columns =
BenchAnalyst, the plain-sandbox baseline (same model, no tools), Biomni A1 and Claude Code; the best value of each row
marked. Grouped by the strength of the evidence. Every number is read from a file, none typed in here:

- registered rounds on fresh data: results/<round>/stats/tasks.csv (means over tasks of 3-run means);
- held-out tasks (eval-v1.1, code frozen before the runs): the table of docs/WRITEUP-draft.md section 3 (its numbers
  come from results/2026-11-1x..2026-11-2x), the BenchAnalyst (Qwen3.6) column, the same model as the sandbox;
- public tasks with the method named (exploratory): results/2026-12-05-public-agent-v18/scores.csv.

    .venv/bin/python docs/poster/make_scorecard.py      # docs/poster/fig_scorecard.svg and .png
"""

import csv
import logging
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = Path(__import__("os").environ.get("BA_RESULTS", ROOT / "results"))  # the results bundle (results/)
RES = RESULTS
sys.path.insert(0, str(HERE))
INK, INK2, RULE, WASH, BAWASH = "#102a4c", "#52514e", "#dce4ee", "#e3f1e8", "#eef5fc"
SYS = ["BA", "SB", "BI", "CC"]
HEAD = {"BA": "BenchAnalyst", "SB": "Plain sandbox\n(same model, no tools)", "BI": "Biomni A1", "CC": "Claude Code"}
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
plt.rcParams.update({"font.family": ["Instrument Sans", "Helvetica Neue", "Arial", "sans-serif"], "svg.fonttype": "none"})


def nums(text):
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text.replace(",", " "))]


def score_of(text):
    """A value to rank by: the midpoint of a range ('0.966-0.970', '2.4-4.8%'), a fraction ('6 of 9', '3/3'), or the
    number; None for '-', 'not run'."""
    t = text.strip()
    if not t or t in ("-", "–") or "not run" in t:
        return None
    m = re.match(r"\s*(\d+)\s*(?:of|/)\s*(\d+)", t)
    if m:
        return int(m.group(1)) / int(m.group(2))
    if t.startswith("~0"):
        return 0.0
    v = nums(t.split("(")[0])
    if not v:
        return None
    rng = re.match(r"\s*~?(-?\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", t)
    return (float(rng.group(1)) + float(rng.group(2))) / 2 if rng else v[0]


# ------------------------------------------------------------------ registered rounds
def registered():
    rounds = [("1", "2026-11-28-confirmatory", {"BA": "BA", "SB": "SB", "BI": "BI", "CC": "CC"}, "v1.3.1"),
              ("2", "2026-12-03-confirmatory-r2", {"BA": "BA", "SB": "SB", "BI": "BI", "CC": "CC"}, "v1.6"),
              ("3", "2026-12-04-confirmatory-r3", {"BA": "BA", "SB": "CC"}, "v1.8")]
    per = defaultdict(lambda: defaultdict(list))
    for lab, d, arms, ver in rounds:
        with open(RES / d / "stats/tasks.csv") as fh:
            for row in csv.DictReader(fh):
                if row["arm"] in arms:
                    per[(row["assay"], lab, ver)][arms[row["arm"]]].append(float(row["score"]))
    out = []
    for assay, name, metric, hi, fmt in (("scrna", "scRNA-seq: naming the cell types", "ARI vs authors", True, "{:.2f}"),
                                         ("seaad", "Brightfield IHC: NeuN+ density (SEA-AD)", "error vs HALO", False,
                                          "{:.2f}")):
        for (a, lab, ver), d in sorted(per.items()):
            if a != assay:
                continue
            vals = {k: sum(v) / len(v) for k, v in d.items()}
            out.append({"name": f"{name}, round {lab} ({ver})", "metric": metric, "hi": hi,
                        "text": {k: fmt.format(v) for k, v in vals.items()}, "score": vals})
    return out


# ------------------------------------------------------------------ held-out (eval-v1.1)
def heldout():
    lines = (ROOT / "docs/WRITEUP-draft.md").read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("## 3. Results (held-out"))
    rows = {}
    for l in lines[start:start + 40]:
        if l.startswith("| ") and not l.startswith("| task") and not l.startswith("| ---"):
            c = [x.strip().replace("**", "").rstrip("*†") for x in l.strip("|").split("|")]
            rows[c[0]] = {"BA": c[2], "SB": c[3], "CC": c[4], "BI": c[5]}
    out = []

    def add(key_prefix, name, metric, hi, pick):
        k = next(k for k in rows if k.startswith(key_prefix))
        text = {s: re.sub(r"(\d)-(\d)", r"\1–\2", pick(s, rows[k][s])) for s in SYS}    # ranges with an en dash
        text = {s: v for s, v in text.items() if v and v not in ("-", "–") and "not run" not in v}
        out.append({"name": name, "metric": metric, "hi": hi, "text": text,
                    "score": {s: score_of(v) for s, v in text.items() if score_of(v) is not None}})

    first = lambda s, v: v.split(" / ")[0]                                      # noqa: E731
    last = lambda s, v: v.split(" / ")[-1]                                      # noqa: E731
    add("HSCT flow", "Flow cytometry: HSCT gating", "F1 vs manual gates", True, first)
    add("ELISA", "ELISA: 5 plates", "median error", False,
        lambda s, v: re.split(r",|\(", v)[0].strip().replace("-", "–"))
    add("ELISA", "ELISA: planted problems flagged", "fraction flagged", True,
        lambda s, v: (f"{m.group(1)}/{m.group(2)}" if (m := re.search(r"(\d+)\s*(?:of|/)\s*(\d+)\s+flagged", v))
                      else ""))
    add("Planted problems, HSCT", "Planted problems: HSCT copy", "found, of 9", True,
        lambda s, v: (m.group(0) if (m := re.match(r"\d+ of \d+", v)) else ("not run" if "not run" in v else v)))
    add("Planted problems, larger", "Planted problems: larger set", "found, of 9 per run", True,
        lambda s, v: ("not run" if "not run" in v else (m.group(0) if (m := re.match(r"[\d, ]+\d", v)) else v)))
    add("Rare populations", "Flow: rare populations (< 1%)", "F1", True, lambda s, v: v.split("(")[0].strip())
    def ari(s, v):
        m = re.match(r"\s*(\d\.\d+)\s+over the (\d+) of (\d+)", v)                 # "0.467 over the 3 of 15 runs ..."
        if m:
            return f"{float(m.group(1)):.2f} ({m.group(2)}/{m.group(3)} runs)"
        m = re.match(r"\s*(\d\.\d+)\s*\((\d+)/(\d+) scored\)", v)                 # "0.636 (12/15 scored)"
        if m:
            return f"{float(m.group(1)):.2f} ({m.group(2)}/{m.group(3)} runs)"
        return f"{float(nums(v)[0]):.2f}" if nums(v) else v
    add("scRNA, 5 sets", "scRNA-seq: 5 sets (BenchAnalyst v1.1)", "ARI", True, ari)
    add("SEA-AD", "IHC: SEA-AD NeuN (v1.1)", "median error", False, lambda s, v: last(s, v).split("(")[0].strip())
    for r in out:                     # "8, 8, 8" ranks by its mean; "0" stays 0
        for s, v in r["text"].items():
            if re.fullmatch(r"[\d, ]+", v) and "," in v:
                r["score"][s] = sum(nums(v)) / len(nums(v)) / 9
    return out


# ------------------------------------------------------------------ public tasks, method named (exploratory)
def public():
    from make_extra import HEADLINE                     # the same headline number per task as the A3 sheet
    path = RES / "2026-12-05-public-agent-v18/scores.csv"
    if not path.exists():
        return []
    rows = list(csv.DictReader(path.open()))
    goal = {  # task -> (higher is better, how to read the headline as an error or a score)
        "survival_lung": True, "qpcr_yuan2006": None, "qpcr_livak2001": None, "plate_bca": False,
        "plate_gdsc2_del": True, "plate_dualluc": True, "wb_licor_cparp_lot2": False, "if_bbbc013_wortmannin": None,
        "multiplex_drlumi": True, "gel_gelgenie": True, "bulkrna_pasilla": None, "proteomics_hye": False,
        "zstack_bbbc024": True, "calcium_neurofinder": True}
    out = []
    for task, name, metric, ref, fn, fmt in HEADLINE:
        vals, txt = {}, {}
        for arm, key in (("ba", "BA"), ("cc", "CC")):
            got = []
            for r in rows:
                if r["arm"] != arm or r["task"] != task:
                    continue
                d = {k: (float(v) if re.fullmatch(r"-?\d+(\.\d+)?(e-?\d+)?", v or "") else (None if v == "" else v))
                     for k, v in r.items()}
                try:
                    v = fn(d)
                except (TypeError, KeyError, ValueError):
                    v = None
                if v is not None and not (isinstance(v, float) and math.isnan(v)):
                    got.append(float(v))
            if got:
                vals[key] = sum(got) / len(got)
                txt[key] = fmt.format(vals[key]) + (f" ({len(got)}/3)" if len(got) < 3 else "")
        hi = goal.get(task)
        sc = {k: (nums(txt[k].split(" (")[0].replace(",", ""))[0] if nums(txt[k]) else v) for k, v in vals.items()}
        if task == "if_bbbc013_wortmannin":   # same method in both arms; the published Z' came from other software
            out.append({"name": name, "metric": metric + " (published 0.94)", "hi": True, "text": txt, "score": {}})
            continue
        if hi is None:                 # a value to match: rank by the distance to the reference
            target = {"qpcr_yuan2006": -0.6848, "qpcr_livak2001": 5.6, "bulkrna_pasilla": 1069}[task]
            sc = {k: abs(v - target) for k, v in sc.items()}          # the shown values, so equal ones tie
            out.append({"name": name, "metric": f"{metric} (ref. {ref})", "hi": False, "match": True, "text": txt,
                        "score": sc})
            continue
        out.append({"name": name, "metric": metric + (f" (ref. {ref})" if ref else ""), "hi": hi, "text": txt, "score": sc})
    return out


# ------------------------------------------------------------------ the Qwen4 matrix (exploratory; eval/QWEN4-MATRIX.md)
MATRIX = RES / "2026-12-06-qwen4-matrix/long.csv"


def matrix():
    """every analysis type, BenchAnalyst's final version and the local baselines on Qwen4, Claude Code's runs: the mean
    accuracy (0-1, a run without the scored output counts 0) per system, from long.csv; None before BA has runs"""
    if not MATRIX.exists():
        return None, None
    from make_matrix import ROWS
    per = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    tag = None
    with MATRIX.open() as fh:
        for r in csv.DictReader(fh):
            if r["status"] == "infra":
                continue
            per[r["assay"]][r["system"]][r["task"]].append((float(r["accuracy"] or 0), r["status"] == "ok"))
            if r["system"] == "BA":
                tag = r["version"]
    if tag is None:
        return None, None
    out = []
    for key, label, _ in ROWS:
        if key not in per:
            continue
        text, score = {}, {}
        for s in SYS:
            tasks = per[key].get(s)
            if not tasks:
                continue
            v = sum(sum(x for x, _ in runs) / len(runs) for runs in tasks.values()) / len(tasks)
            ok = sum(o for runs in tasks.values() for _, o in runs)
            n = sum(len(runs) for runs in tasks.values())
            text[s] = f"{v:.2f}" + (f" ({ok}/{n})" if ok < n else "")
            score[s] = round(v, 2)
        out.append({"name": label.rstrip("*"), "metric": "accuracy, 0-1", "hi": True, "text": text, "score": score})
    return out, tag


def best(row):
    sc = row["score"]
    if len(sc) < 2:
        return set()
    b = max(sc.values()) if row["hi"] else min(sc.values())
    return {k for k, v in sc.items() if abs(v - b) <= 1e-9 + 0.005 * abs(b)}


def main():
    groups = [("Registered rounds on fresh data (BenchAnalyst and baselines on Qwen3.6-35B)", registered()),
              ("Held-out tasks, code frozen before the runs (eval-v1.1; Biomni A1 on Ornith-35B)", heldout()),
              ("Public data with the method named (exploratory; BenchAnalyst v1.8 on Qwen4-35B, 3 runs each)", public())]
    mx, tag = matrix()
    if mx:   # one BenchAnalyst version and one local model for every system: replaces the v1.8 public-task rows
        groups[-1] = (f"Every analysis type on one model (exploratory): BenchAnalyst {tag}, sandbox and Biomni A1 on "
                      "Qwen4-35B; Claude Code's runs", mx)
    n_rows = sum(len(g) + 1 for _, g in groups) + 2.3
    rh = 0.34
    fig = plt.figure(figsize=(15.5, n_rows * rh + 1.2))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, n_rows + 1.5)
    ax.axis("off")
    X = {"name": 1, "metric": 33, "BA": 54, "SB": 66, "BI": 78, "CC": 90}
    W = 11.4
    y = n_rows + 0.6
    ax.text(X["name"], y, "Every analysis benchmarked against another system", fontsize=17, fontweight="bold", color=INK,
            va="center")
    y -= 1.1
    for k in ("name", "metric"):
        ax.text(X[k], y, {"name": "Analysis", "metric": "Metric"}[k], fontsize=11.5, color=INK2, va="center",
                fontweight="bold")
    for s in SYS:
        ax.text(X[s], y, HEAD[s], fontsize=11.5, color=INK if s == "BA" else INK2, ha="center", va="center",
                fontweight="bold", linespacing=1.0)
    y -= 1.05
    ax.plot([0.5, 99.5], [y + 0.5, y + 0.5], color=INK, lw=1.2)
    for title, rows in groups:
        ax.text(X["name"], y, title, fontsize=11.5, color=INK, va="center", fontweight="bold")
        y -= 1
        for r in rows:
            win = best(r)
            ax.add_patch(Rectangle((X["BA"] - W / 2, y - 0.46), W, 0.92, color=BAWASH, lw=0, zorder=0))
            ax.text(X["name"], y, r["name"], fontsize=10.5, color=INK, va="center")
            arrow = "≈" if r.get("match") else ("↑" if r["hi"] else "↓")
            ax.text(X["metric"], y, f"{r['metric']} {arrow}", fontsize=9.8, color=INK2, va="center")
            for s in SYS:
                t = r["text"].get(s)
                if t is None:
                    ax.text(X[s], y, "not run", fontsize=9.5, color="#9aa6b5", ha="center", va="center")
                    continue
                if s in win:
                    ax.add_patch(Rectangle((X[s] - W / 2 + 0.6, y - 0.4), W - 1.2, 0.8, color=WASH, lw=0, zorder=1))
                ax.text(X[s], y, ("✓ " if s in win else "") + t, fontsize=10.2, color=INK, ha="center", va="center",
                        fontweight="bold" if s in win else "normal", zorder=2)
            ax.plot([0.5, 99.5], [y - 0.5, y - 0.5], color=RULE, lw=0.6)
            y -= 1
        y -= 0.25
    ax.text(X["name"], y + 0.2, "✓ best in the row; ↑ higher is better, ↓ lower is better, ≈ closest to the reference wins; "
            "a range is the spread over 3 runs (ranked by its midpoint)."
            + (" Last group: mean accuracy over 3 runs per task (1 = matches the reference; a run without the scored "
               "output counts 0; (k/n) = runs with output), mapping in eval/QWEN4-MATRIX.md." if mx else ""), fontsize=9.5, color=INK2,
            va="center", wrap=True)
    out = HERE / "fig_scorecard.svg"
    fig.savefig(out, bbox_inches="tight")
    fig.savefig(out.with_suffix(".png"), bbox_inches="tight", dpi=170)
    print(out)
    for title, rows in groups:
        print("==", title)
        for r in rows:
            print(f"  {r['name']:48s} best={sorted(best(r))} {r['text']}")


if __name__ == "__main__":
    main()
