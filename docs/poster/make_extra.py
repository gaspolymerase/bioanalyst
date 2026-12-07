"""Panels for the A3 sheet printed beside the poster (extra.html): exploratory results, drawn from the result files
(no numbers typed in by hand). Each panel is drawn only when its results exist.

    .venv/bin/python docs/poster/make_extra.py
    uv run --no-project --with playwright --with pillow python docs/poster/build.py --extra     # extra.pdf (A3)

- fig_extra_model.svg: the same BenchAnalyst code (eval-v1.8-rc1) with two local models, Qwen3.6-35B-A3B and
  Qwen4-35B-A3B, on the 30 scRNA sets seen so far (rounds 1-3), with Claude Code's registered runs on the same sets.
  Reads results/2026-12-04-qwen4-devcheck/stats_r{1,2,3}/tasks.csv (arm BA = Qwen4, SB = Qwen3.6, CC).
"""

import csv
import logging
import os
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = Path(__import__("os").environ.get("BA_RESULTS", ROOT / "results"))  # the results bundle (results/)
Q4 = Path(os.environ.get("EXTRA_Q4", RESULTS / "2026-12-04-qwen4-devcheck"))  # EXTRA_Q4: a trial folder

BA, NAVY, INK, INK2, GRID = "#2a78d6", "#102a4c", "#0b0b0b", "#52514e", "#e4e2dc"
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
plt.rcParams.update({                   # the SVG names the font; extra.html supplies it (build.py inlines the SVG)
    "font.family": ["Instrument Sans", "Helvetica Neue", "Arial", "sans-serif"],
    "svg.fonttype": "none", "font.size": 13, "axes.edgecolor": INK2, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2,
})


def per_round():
    """{round: {arm: {task: mean ARI}}} from the ablation's per-round stats, or None if they are not all there."""
    out = {}
    for r in (1, 2, 3):
        p = Q4 / f"stats_r{r}" / "tasks.csv"
        if not p.exists():
            return None
        d = defaultdict(dict)
        with p.open() as fh:
            for row in csv.DictReader(fh):
                if row["assay"] == "scrna":
                    d[row["arm"]][row["task"]] = float(row["score"])
        out[r] = d
    return out


def model_panel(data):
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(14.2, 6.2), gridspec_kw={"width_ratios": [1, 1.0], "wspace": 0.38})
    marks = {1: "o", 2: "s", 3: "^"}
    better = worse = 0
    for r, d in data.items():
        tasks = sorted(set(d["BA"]) & set(d["SB"]))
        x = [d["SB"][t] for t in tasks]
        y = [d["BA"][t] for t in tasks]
        better += sum(b > a + 0.02 for a, b in zip(x, y))
        worse += sum(b < a - 0.02 for a, b in zip(x, y))
        ax.scatter(x, y, s=70, marker=marks[r], color=BA, edgecolor="white", linewidth=0.8, zorder=3,
                   label=f"Round {r}")
    ax.plot([0, 1], [0, 1], color=INK2, lw=1, zorder=1)
    ax.fill_between([0, 1], [-0.02, 0.98], [0.02, 1.02], color=GRID, zorder=0)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_aspect("equal")
    ax.set_xlabel("ARI with Qwen3.6 (mean of 3 runs)", fontsize=14)
    ax.set_ylabel("ARI with Qwen4 (mean of 3 runs)", fontsize=14)
    ax.set_title("Each dataset, same code", loc="left", fontsize=17, fontweight="bold", color=INK, pad=10)
    n = sum(len(set(d["BA"]) & set(d["SB"])) for d in data.values())
    ax.text(0.03, 0.97, f"above the line: Qwen4 better\n{better} of {n} sets better by > 0.02, {worse} worse",
            transform=ax.transAxes, va="top", fontsize=12.5, color=INK2)
    ax.legend(loc="lower right", frameon=False, fontsize=12, handletextpad=0.2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)

    rows = [(f"Round {r}", d) for r, d in data.items()]
    allr = {arm: {f"{r}:{t}": v for r, d in data.items() for t, v in d[arm].items()} for arm in ("BA", "SB", "CC")}
    rows.append((f"All {len(set(allr['BA']) & set(allr['SB']))}", allr))
    arms = [("SB", "Qwen3.6", dict(marker="o", color=BA, ms=13)),
            ("BA", "Qwen4", dict(marker="D", color=NAVY, ms=11)),
            ("CC", "Claude Code", dict(marker="o", mfc="white", mec=INK, mew=2, color=INK, ms=13))]
    for i, (label, d) in enumerate(rows):
        y = len(rows) - 1 - i
        means = {a: sum(d[a].values()) / len(d[a]) for a, _, _ in arms if d.get(a)}
        lo, hi = min(means.values()), max(means.values())
        ax2.plot([lo, hi], [y, y], color=GRID, lw=5, zorder=1, solid_capstyle="round")
        tr = ax2.get_yaxis_transform()               # x in axes fractions, y in data: a value table beside the dots
        for k, (a, lab, st) in enumerate(arms):
            if a in means:
                ax2.plot([means[a]], [y], linestyle="none", zorder=3, **st)
                ax2.text(1.06 + 0.2 * k, y, f"{means[a]:.3f}", transform=tr, ha="left", va="center", fontsize=13.5,
                         color=INK if a != "CC" else INK2, fontweight="bold" if a == "BA" else "normal",
                         clip_on=False)
            if i == 0:
                ax2.text(1.06 + 0.2 * k, len(rows) - 0.45, lab.replace(" ", "\n"), transform=tr, ha="left",
                         va="bottom", fontsize=12, color=INK2, clip_on=False)
        if i == len(rows) - 1:
            ax2.axhline(y + 0.62, color=GRID, lw=1)
    ax2.set_yticks(range(len(rows)), [r[0] for r in reversed(rows)], fontsize=14)
    ax2.tick_params(axis="y", length=0, colors=INK)
    ax2.set_ylim(-0.6, len(rows) - 0.3)
    ax2.set_xlim(0.35, 0.85)
    ax2.set_xlabel("mean ARI vs the authors' cell types", fontsize=14)
    ax2.set_title("Means by round", loc="left", fontsize=17, fontweight="bold", color=INK, pad=10)
    ax2.grid(axis="x", color=GRID, lw=0.8)
    ax2.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax2.spines[s].set_visible(False)
    handles = [Line2D([], [], linestyle="none", **st, label=lab) for _, lab, st in arms]
    ax2.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=3, frameon=False, fontsize=13,
               handletextpad=0.3, columnspacing=1.6)
    out = HERE / "fig_extra_model.svg"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(out)
    allm = {a: sum(allr[a].values()) / len(allr[a]) for a in ("BA", "SB", "CC")}
    keys = sorted(set(allr["BA"]) & set(allr["SB"]))
    from scipy.stats import wilcoxon
    p = wilcoxon([allr["BA"][k] for k in keys], [allr["SB"][k] for k in keys], alternative="greater").pvalue
    diff = allm["BA"] - allm["SB"]
    if abs(diff) < 0.02 and p >= 0.05:
        reading = ("Swapping the model leaves the result where it was. BenchAnalyst's names come from its marker panels "
                   "and references, and the model mostly accepts them, so what limits naming is the panels, not the model.")
    elif diff > 0 and p < 0.05:
        reading = "Qwen4 names cell types better than Qwen3.6 with the same tools."
    else:
        reading = "Qwen4 does not name cell types better than Qwen3.6 with the same tools."
    return {"n_sets": len(keys), "all": {a: f"{v:.3f}" for a, v in allm.items()}, "better": better, "worse": worse,
            "p": f"{p:.2f}" if p >= 0.01 else f"{p:.1e}", "diff": f"{diff:+.3f}", "reading": reading,
            "rounds": {lab: {a: f"{sum(d[a].values()) / len(d[a]):.3f}" for a in ("BA", "SB", "CC") if d.get(a)}
                       for lab, d in rows}}


PUBLIC = RESULTS / "2026-12-05-public-agent-v18/scores.csv"
# one headline number per task and run: (label, reference, how to read it from a scores.csv row, format)
def _species_err(r):
    import math
    v = [abs(r.get("human_median_log2fc") - 0), abs(r.get("yeast_median_log2fc") - 1),
         abs(r.get("ecoli_median_log2fc") + 2)]
    return None if any(x is None or (isinstance(x, float) and math.isnan(x)) for x in v) else max(v)


HEADLINE = [
    ("survival_lung", "Survival (R lung)", "values matching R, of 16", "16", lambda r: r.get("values_matching_R"), "{:.0f}"),
    ("qpcr_yuan2006", "qPCR (Yuan 2006)", "ddCt", "-0.685", lambda r: r.get("ddct"), "{:.3f}"),
    ("qpcr_livak2001", "qPCR (Livak 2001)", "fold change", "5.6", lambda r: r.get("fold_change"), "{:.2f}"),
    ("plate_bca", "BCA protein", "max error vs author, %", "0", lambda r: 100 * r["max_rel_diff"] if r.get("max_rel_diff") is not None else None, "{:.2f}"),
    ("plate_gdsc2_del", "GDSC2 IC50", "r with published log IC50", "1", lambda r: r.get("pearson_r_log10_ic50"), "{:.3f}"),
    ("plate_dualluc", "Dual luciferase", "constructs within 1%, of 51", "51", lambda r: r.get("n_compared") if (r.get("max_rel_diff") or 1) < 0.01 else 0, "{:.0f}"),
    ("wb_licor_cparp_lot2", "Western blot (LI-COR)", "median error vs Image Studio, %", "0", lambda r: 100 * r["normalized_median_rel"] if r.get("normalized_median_rel") is not None else None, "{:.0f}"),
    ("if_bbbc013_wortmannin", "IF translocation (BBBC013)", "Z'", "0.94 published", lambda r: r.get("zprime_reported"), "{:.2f}"),
    ("multiplex_drlumi", "Multiplex (xPONENT)", "% within 20% of vendor", "100", lambda r: 100 * r["within_20pct"] if r.get("within_20pct") is not None else None, "{:.0f}"),
    ("gel_gelgenie", "DNA gel (GelGenie)", "% bands within 10% of true size", "100", lambda r: 100 * r["within_10pct"] if r.get("within_10pct") is not None else None, "{:.0f}"),
    ("bulkrna_pasilla", "Bulk RNA-seq (pasilla)", "genes at FDR 0.1", "1,069 (DESeq2)", lambda r: r.get("padj01"), "{:,.0f}"),
    ("proteomics_hye", "Proteomics (HYE mix)", "worst species log2 error", "0", _species_err, "{:.2f}"),
    ("zstack_bbbc024", "3-D nuclei (BBBC024)", "F1 at IoU 0.5", "1.0", lambda r: r.get("f1_iou50_pooled"), "{:.2f}"),
    ("calcium_neurofinder", "Calcium ROIs (Neurofinder)", "recall of annotated cells", "1", lambda r: r.get("recall"), "{:.2f}"),
]


def public_panel():
    """Item 1 (BenchAnalyst, Qwen4) and item 2 (Claude Code) on the 14 public tasks: a table of each run's headline
    number beside the reference, from scores.csv (both arms scored together)."""
    import math
    import pandas as pd
    if not PUBLIC.exists():
        return None
    df = pd.read_csv(PUBLIC)
    if not {"ba", "cc"} <= set(df.arm):
        return None

    def cell(arm, task, fn, fmt):
        rows = df[(df.arm == arm) & (df.task == task)].sort_values("run")
        out = []
        for _, r in rows.iterrows():
            d = {k: (None if (isinstance(v, float) and math.isnan(v)) else v) for k, v in r.items()}
            try:
                v = fn(d)
            except (TypeError, KeyError):
                v = None
            txt = "–" if v is None or (isinstance(v, float) and math.isnan(v)) else fmt.format(v)
            mark = "" if str(d.get("finished")) in ("True", "1", "1.0") else "†"
            out.append(f"{txt}{mark}")
        return " · ".join(out)
    body = []
    for task, name, metric, ref, fn, fmt in HEADLINE:
        body.append(f"<tr><th>{name}<span>{metric}</span></th><td>{ref}</td><td class='ba'>{cell('ba', task, fn, fmt)}</td>"
                    f"<td>{cell('cc', task, fn, fmt)}</td></tr>")
    fin = {a: int(df[df.arm == a].finished.astype(str).isin(["True", "1", "1.0"]).sum()) for a in ("ba", "cc")}
    n = {a: int((df.arm == a).sum()) for a in ("ba", "cc")}
    wall = {a: df[df.arm == a].wall_s.median() / 60 for a in ("ba", "cc")}
    table = ("<table class='pub'><thead><tr><th>task (headline number)</th><th>reference</th><th>BenchAnalyst, Qwen4</th>"
             "<th>Claude Code</th></tr></thead><tbody>" + "".join(body) + "</tbody></table>")
    return {"table_html": table, "fin_ba": fin["ba"], "fin_cc": fin["cc"], "n_ba": n["ba"], "n_cc": n["cc"],
            "min_ba": f"{wall['ba']:.0f}", "min_cc": f"{wall['cc']:.0f}"}


def main():
    import datetime
    import json
    values = {"date": datetime.date.today().strftime("%-d %B %Y")}
    data = per_round()
    if data is None:
        print("the Qwen4 ablation's per-round stats are not all there yet: no model panel")
    else:
        values["model"] = model_panel(data)
    pub = public_panel()
    if pub is None:
        print("item 1 and item 2 are not both scored yet: no public-task panel")
    else:
        values["public"] = pub
    (HERE / "extra_values.json").write_text(json.dumps(values, indent=1) + "\n")
    print(json.dumps(values, indent=1))


if __name__ == "__main__":
    main()
