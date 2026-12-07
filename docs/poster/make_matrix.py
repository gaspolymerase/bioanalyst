"""BenchAnalyst against each system on every analysis type, on one model (eval/QWEN4-MATRIX.md; exploratory): three
panels (vs the plain sandbox, vs Biomni A1, vs Claude Code), one row per analysis type grouped by family, each bar
BenchAnalyst's accuracy minus the other system's in points. Every number is read from long.csv; none is typed in.

    .venv/bin/python docs/poster/make_matrix.py        # docs/poster/fig_matrix.svg (+ .png beside it)

Accuracy is on one 0-1 scale (1 = matches the reference; the mapping is in eval/qwen4_matrix.py ACC and the plan).
A run without the scored output counts 0 (intention to treat); infrastructure failures (status infra) are left out.
A task's value is the mean of its runs; a type's, the mean over its tasks that both systems ran.
"""

import csv
import logging
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = Path(__import__("os").environ.get("BA_RESULTS", ROOT / "results"))  # the results bundle (results/)
import os  # noqa: E402
LONG = Path(os.environ.get("MATRIX_LONG", RESULTS / "2026-12-06-qwen4-matrix/long.csv"))
INK, INK2, INK3, GRID = "#0b0b0b", "#52514e", "#8a8984", "#e4e2dc"
SCOL = {"BA": "#2a78d6", "SB": "#eb6834", "BI": "#1baf7a", "CC": INK}
NAME = {"BA": "BenchAnalyst", "SB": "Plain sandbox", "BI": "Biomni A1", "CC": "Claude Code"}
TIE = 0.02          # within 2 points of accuracy = a tie
# (assay in long.csv, row label, family), in the figure's order
ROWS = [
    ("Flow cytometry, HSCT gating", "Flow cytometry (HSCT gating)", "Cytometry & omics"),
    ("scRNA-seq cell types (10 sets)", "scRNA-seq (cell types, 10 sets)", "Cytometry & omics"),
    ("Bulk RNA-seq (DE genes)", "Bulk RNA-seq (DE genes)", "Cytometry & omics"),
    ("Proteomics (HYE mix)", "Proteomics (HYE mix)", "Cytometry & omics"),
    ("ELISA (5 plates)", "ELISA (5 plates)", "Plate assays"),
    ("BCA protein assay", "BCA protein assay", "Plate assays"),
    ("Dose-response IC50 (GDSC2)", "Dose-response IC50", "Plate assays"),
    ("Dual luciferase", "Dual luciferase", "Plate assays"),
    ("Multiplex immunoassay", "Multiplex immunoassay", "Plate assays"),
    ("qPCR, ddCt (Yuan 2006)", "qPCR, ddCt", "Molecular biology"),
    ("qPCR, fold change (Livak 2001)", "qPCR, fold change", "Molecular biology"),
    ("Western blot (LI-COR)", "Western blot", "Molecular biology"),
    ("DNA gel sizing", "DNA gel sizing", "Molecular biology"),
    ("Brightfield IHC, NeuN (6 donors)", "Brightfield IHC (NeuN, 6 donors)", "Imaging & in vivo"),
    ("3-D nuclei (BBBC024)", "3-D nuclei", "Imaging & in vivo"),
    ("Calcium imaging (Neurofinder)", "Calcium imaging", "Imaging & in vivo"),
    ("IF translocation (BBBC013)", "IF translocation*", "Imaging & in vivo"),
    ("Survival analysis", "Survival analysis", "Imaging & in vivo"),
]
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
plt.rcParams.update({"font.family": ["Instrument Sans", "Helvetica Neue", "Arial", "sans-serif"], "svg.fonttype": "none",
                     "font.size": 12, "axes.edgecolor": INK2, "xtick.color": INK2, "ytick.color": INK})


def load():
    """{assay: {task: {system: [(accuracy, status), ...]}}}, the BA tag, the models"""
    per = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    tag, models = "BenchAnalyst", {}
    with LONG.open() as fh:
        for r in csv.DictReader(fh):
            if r["status"] == "infra":
                continue
            per[r["assay"]][r["task"]][r["system"]].append((float(r["accuracy"] or 0), r["status"]))
            models[r["system"]] = r["model"]
            if r["system"] == "BA":
                tag = r["version"]
    return per, tag, models


def compare(tasks, opp):
    """BA minus opp over the tasks both ran: (difference, BA mean, opp mean, incomplete-run note, tasks used, tasks)"""
    both = [t for t, d in tasks.items() if d.get("BA") and d.get(opp)]
    if not both:
        return None
    mean = lambda xs: sum(xs) / len(xs)                                     # noqa: E731
    a = mean([mean([x for x, _ in tasks[t]["BA"]]) for t in both])
    b = mean([mean([x for x, _ in tasks[t][opp]]) for t in both])
    notes = []
    for s in ("BA", opp):
        ok = sum(st == "ok" for t in both for _, st in tasks[t][s])
        n = sum(len(tasks[t][s]) for t in both)
        want = 3 * len(both)
        if ok < want:
            notes.append(f"{'BA' if s == 'BA' else {'SB': 'SB', 'BI': 'BI', 'CC': 'CC'}[s]} {ok}/{max(n, want)}")
    return a - b, a, b, " · ".join(notes), len(both), len(tasks)


SHORT = {"SB": "sandbox", "BI": "Biomni A1", "CC": "Claude Code"}
POSTER_LABEL = {   # shorter row labels for the poster's narrow column (the caption names the datasets)
    "Flow cytometry (HSCT gating)": "Flow cytometry", "scRNA-seq (cell types, 10 sets)": "scRNA-seq (10 sets)",
    "Bulk RNA-seq (DE genes)": "Bulk RNA-seq", "Proteomics (HYE mix)": "Proteomics", "BCA protein assay": "BCA protein",
    "Dose-response IC50": "Dose-response", "Multiplex immunoassay": "Multiplex", "qPCR, ddCt": "qPCR ΔΔCt",
    "qPCR, fold change": "qPCR fold change", "Brightfield IHC (NeuN, 6 donors)": "Brightfield IHC",
    "Survival analysis": "Survival"}


def main():
    per, tag, models = load()
    draw(per, tag, models, poster=False)
    draw(per, tag, models, poster=True)


def draw(per, tag, models, poster=False):
    """poster=False: the full figure with its notes and footnotes (fig_matrix.svg). poster=True: for the poster's
    column (fig_matrix_poster.svg): narrower, larger type, no title, notes or footnotes (the poster's caption carries
    them)."""
    rows = [(key, label, fam) for key, label, fam in ROWS if key in per]
    n = len(rows)
    size = (6.3, 0.42 * n + 1.0) if poster else (15.5, 0.5 * n + 2.4)
    fig, axes = plt.subplots(1, 3, figsize=size, sharey=True, gridspec_kw={"wspace": 0.09 if poster else 0.07})
    summary = []
    for ax, opp in zip(axes, ("SB", "BI", "CC")):
        win = tie = lose = missing = 0
        for i, (key, label, fam) in enumerate(rows):
            y = n - 1 - i
            got = compare(per[key], opp)
            if got is None:
                ax.text(0, y, "not run", ha="center", va="center", fontsize=10, color=INK3,
                        bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none"), zorder=5)
                missing += 1
                continue
            d, a, b, note, used, total = got
            summary.append((label, opp, round(a, 3), round(b, 3), round(d, 3), note, f"{used}/{total}"))
            if total > used:
                note = (note + " · " if note else "") + f"{used} of {total} tasks"
            if abs(d) <= TIE:
                ax.plot([0], [y], marker="o", ms=7, mfc="white", mec=INK3, mew=1.5, zorder=5)
                tie += 1
                end = 0.0
            else:
                col = SCOL["BA"] if d > 0 else SCOL[opp]
                hollow = d < 0 and opp == "CC"
                ax.barh(y, d, height=0.62, color="white" if hollow else col, edgecolor=col, lw=1.4 if hollow else 0,
                        zorder=3)
                win += d > 0
                lose += d < 0
                end = d
            if note and not poster:     # runs without a scored output (they count 0), or tasks one side lacks
                # in the empty half of the row, so the note never runs into the row labels or the next panel: past
                # a short right bar's end, else on the other side of zero
                if 0 <= end <= 0.45:
                    x, ha = end + (0.06 if end == 0.0 else 0.03), "left"
                elif end > 0.45:
                    x, ha = -0.04, "right"
                else:
                    x, ha = 0.04, "left"
                ax.text(x, y, note, ha=ha, va="center", fontsize=8.5, color=INK2, zorder=6)
        ax.axvline(0, color=INK2, lw=1, zorder=4)
        ax.set_xlim(-1.05, 1.05)
        if poster:              # three narrow panels: the outer 100s would run into the next panel's
            ax.set_xticks([-1, -0.5, 0, 0.5, 1], ["", "50", "0", "50", "100"] if opp != "CC" else
                          ["", "50", "0", "50", "100"])
        else:
            ax.set_xticks([-1, -0.5, 0, 0.5, 1], ["100", "50", "0", "50", "100"])
        ax.grid(axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        if poster:
            ax.set_title(f"vs {SHORT[opp]}", fontsize=12, fontweight="bold", loc="left", color=INK, pad=30)
            ax.text(0, 1.006, f"{win} better, {tie} tie\n{lose} worse" + (f", {missing} not run" if missing else ""),
                    transform=ax.transAxes, fontsize=9, color=INK2, va="bottom", linespacing=1.15)
            ax.tick_params(axis="x", labelsize=8.5)
        else:
            ax.set_title(f"vs {NAME[opp]}", fontsize=15, fontweight="bold", loc="left", color=INK, pad=26)
            ax.text(0, 1.012, f"BenchAnalyst better on {win}, tie {tie}, worse on {lose}"
                    + (f"  ({missing} not run)" if missing else ""), transform=ax.transAxes, fontsize=11, color=INK2,
                    va="bottom")
            ax.text(0.665, -0.055, "BenchAnalyst better", transform=ax.transAxes, ha="left", va="top", fontsize=10.5,
                    color=INK)
            ax.text(0.045, -0.055, f"{NAME[opp]} better", transform=ax.transAxes, ha="left", va="top", fontsize=10.5,
                    color=INK)
            ax.plot([0.64], [-0.067], marker="s", ms=8, color=SCOL["BA"], transform=ax.transAxes, clip_on=False)
            ax.plot([0.02], [-0.067], marker="s", ms=8, mfc="white" if opp == "CC" else SCOL[opp], mec=SCOL[opp],
                    mew=1.4, transform=ax.transAxes, clip_on=False)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(range(n), [(POSTER_LABEL.get(label, label) if poster else label) for _, label, _ in reversed(rows)],
                       fontsize=11 if poster else 11.5)
    axes[0].tick_params(axis="y", length=0)
    prev = None
    for i, (_, _, fam) in enumerate(rows):
        if fam != prev:
            if i:
                for ax in axes:
                    ax.axhline(n - i - 0.5, color=GRID, lw=1.2)
            if not poster:      # the poster's rows are too close for a label between groups; the rules remain
                axes[0].text(-0.62, n - i - 0.62, fam.upper(), transform=axes[0].get_yaxis_transform(), ha="left",
                             va="bottom", fontsize=8.5, color=INK3, fontweight="bold")
        prev = fam
    axes[0].set_ylim(-0.6, n - 0.2)
    if poster:
        out = Path(os.environ.get("MATRIX_FIG", HERE / "fig_matrix.svg"))
        out = out.with_name(out.stem + "_poster.svg")
        fig.savefig(out, bbox_inches="tight")
        fig.savefig(out.with_suffix(".png"), bbox_inches="tight", dpi=200)
        plt.close(fig)
        print(out)
        return
    fig.legend(handles=[Line2D([], [], marker="o", ls="none", ms=7, mfc="white", mec=INK3, mew=1.5,
                               label="tie (within 2 points)")], loc="lower right", frameon=False, fontsize=10.5,
               bbox_to_anchor=(0.985, -0.005))
    fig.suptitle(f"BenchAnalyst {tag} against each system, every analysis type (difference in accuracy points)",
                 x=0.01, ha="left", fontsize=17, fontweight="bold", y=1.0)
    local = models.get("BA", "Qwen4")
    fig.text(0.01, -0.035,
             f"BenchAnalyst {tag}, the plain sandbox (the same model without BenchAnalyst's tools) and Biomni A1 run on "
             f"{local}; Claude Code: its earlier runs on the same tasks (the user's subscription). 3 runs per task each. "
             "Exploratory: every task was seen during development.", fontsize=10, color=INK2, wrap=True)
    fig.text(0.01, -0.075,
             "Accuracy 0-1 (1 = matches the reference): ARI, F1, r and recall as they are; fractional errors 1 - e; "
             "counts / items; values to match 1 - |v - ref| / ref; log2 errors 1 - (2^e - 1); clipped to [0, 1]. "
             "A run without the scored output counts 0; 'BA 2/3' = runs with a scored output.",
             fontsize=10, color=INK2)
    fig.text(0.01, -0.105, "* IF translocation: 1 - |Z' - 0.94| / 0.94; the published Z' (0.94) came from other "
             "software, so this row is the weakest reference.", fontsize=10, color=INK2)
    out = Path(os.environ.get("MATRIX_FIG", HERE / "fig_matrix.svg"))
    fig.savefig(out, bbox_inches="tight")
    fig.savefig(out.with_suffix(".png"), bbox_inches="tight", dpi=200)
    plt.close(fig)
    print(out)
    print(f"{'row':34s} opp     BA    other   diff  incomplete  tasks")
    for label, opp, a, b, d, note, used in summary:
        print(f"{label:34s} {opp:3s} {a:6.3f} {b:6.3f} {d:+7.3f}  {note:18s} {used}")


if __name__ == "__main__":
    main()
