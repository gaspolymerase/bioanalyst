"""BenchAnalyst, the plain-sandbox baseline, Biomni A1 and Claude Code in the registered rounds, drawn from the rounds' per-task means (no numbers
typed in by hand).

    .venv/bin/python docs/poster/make_systems.py        # docs/poster/fig_systems.svg (+ .png beside it)

Reads results/<round>/stats/tasks.csv (local, not in git): one row per task and arm, the task's mean over its 3
runs. Round 3 registered BenchAnalyst against Claude Code only (its "SB" column is Claude Code), so Biomni A1 has no
round-3 column, nor does the plain-sandbox baseline (the same model in a bare Python sandbox, rounds 1-2).
"""

import csv
import logging
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.patheffects as pe  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = Path(__import__("os").environ.get("BA_RESULTS", ROOT / "results"))  # the results bundle (results/)
R = RESULTS
# (label, BenchAnalyst version, tasks.csv, {arm in the file: system})
ROUNDS = [
    ("Round 1", "v1.3.1", R / "2026-11-28-confirmatory/stats/tasks.csv", {"BA": "BA", "SB": "SB", "BI": "BI", "CC": "CC"}),
    ("Round 2", "v1.6", R / "2026-12-03-confirmatory-r2/stats/tasks.csv", {"BA": "BA", "SB": "SB", "BI": "BI", "CC": "CC"}),
    ("Round 3", "v1.8", R / "2026-12-04-confirmatory-r3/stats/tasks.csv", {"BA": "BA", "SB": "CC"}),
]
SYSTEMS = [  # key, name, model, colour (None: hollow ink, as on the poster), offset within a round
    ("BA", "BenchAnalyst", "Qwen3.6-35B, local", "#2a78d6", -0.33),
    ("SB", "Plain sandbox (baseline)", "same model, no tools", "#eb6834", -0.11),
    ("BI", "Biomni A1", "same model", "#1baf7a", 0.11),
    ("CC", "Claude Code", "frontier model", None, 0.33),
]
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e2dc"

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
plt.rcParams.update({"font.family": ["Instrument Sans", "Helvetica Neue", "Arial", "sans-serif"], "svg.fonttype": "none",
                     "font.size": 13, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK,
                     "ytick.color": INK2})


def load():
    """{assay: {round label: {system: [per-task means]}}}"""
    out = defaultdict(lambda: defaultdict(dict))
    for label, _, path, arms in ROUNDS:
        per = defaultdict(lambda: defaultdict(list))
        with path.open() as fh:
            for row in csv.DictReader(fh):
                if row["arm"] in arms:
                    per[row["assay"]][arms[row["arm"]]].append(float(row["score"]))
        for assay, d in per.items():
            out[assay][label] = dict(d)
    return out


def panel(ax, data, rounds, title, ylabel, ylim, better):
    for i, (label, ver) in enumerate(rounds):
        got = data.get(label, {})
        for key, name, _, colour, off in SYSTEMS:
            x0 = i + off
            vals = got.get(key)
            if not vals:
                ax.text(x0, ylim[0] + 0.03 * (ylim[1] - ylim[0]), "not run", ha="center", va="bottom", fontsize=11,
                        color=INK2, rotation=90)
                continue
            n = len(vals)
            xs = [x0 + (j - (n - 1) / 2) * 0.10 / max(n - 1, 1) for j in range(n)]
            vs = sorted(vals)
            if colour:
                ax.scatter(xs, vs, s=34, color=colour, alpha=0.55, edgecolor="white", linewidth=0.6, zorder=3)
            else:
                ax.scatter(xs, vs, s=34, facecolor="white", edgecolor=INK, linewidth=1.1, alpha=0.8, zorder=3)
            m = sum(vals) / n
            ax.plot([x0 - 0.085, x0 + 0.085], [m, m], color=colour or INK, lw=3, solid_capstyle="round", zorder=4)
            ax.text(x0, m + 0.025 * (ylim[1] - ylim[0]), f"{m:.2f}", ha="center", va="bottom", fontsize=12,
                    color=INK, fontweight="bold" if key == "BA" else "normal", zorder=6,
                    path_effects=[pe.withStroke(linewidth=4, foreground="white")])   # readable over the dots
    ax.set_xticks(range(len(rounds)), [f"{lab}\nBenchAnalyst {v}" for lab, v in rounds], fontsize=12.5)
    ax.tick_params(axis="x", length=0)
    ax.set_xlim(-0.6, len(rounds) - 0.4)
    ax.set_ylim(*ylim)
    ax.set_ylabel(ylabel, fontsize=13)
    ax.set_title(title, loc="left", fontsize=16, fontweight="bold", color=INK, pad=24)
    ax.text(0, 1.02, better, transform=ax.transAxes, fontsize=12, color=INK2, va="bottom")
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for i in range(1, len(rounds)):
        ax.axvline(i - 0.5, color=GRID, lw=1)


def main():
    d = load()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(14, 6.4), gridspec_kw={"width_ratios": [3, 2.1], "wspace": 0.22})
    panel(a1, d["scrna"], [(r[0], r[1]) for r in ROUNDS], "Single-cell RNA-seq: naming the cell types",
          "ARI vs the authors' cell types", (0, 1.0), "higher is better · each dot one dataset (10 per round)")
    panel(a2, d["seaad"], [(r[0], r[1]) for r in ROUNDS[:2]], "Brightfield IHC: NeuN+ density (SEA-AD)",
          "median relative error vs HALO", (0, 2.1), "lower is better · each dot one donor (12 per round)")
    handles = [Line2D([], [], marker="o", linestyle="none", markersize=9, markerfacecolor=c or "white",
                      markeredgecolor=c or INK, markeredgewidth=1.2, label=f"{name}  ({model})")
               for _, name, model, c, _ in SYSTEMS]
    fig.legend(handles=handles, loc="lower center", ncol=4, frameon=False, fontsize=13, bbox_to_anchor=(0.5, -0.11),
               handletextpad=0.4, columnspacing=1.6)
    fig.text(0.01, -0.16, "Registered rounds on fresh data; each dot is the mean of 3 runs, the bar the system's mean. "
             "Round 3 compared BenchAnalyst with Claude Code only. The plain sandbox is the same model without BenchAnalyst's tools.",
             fontsize=11, color=INK2)
    out = HERE / "fig_systems.svg"
    fig.savefig(out, bbox_inches="tight")
    fig.savefig(out.with_suffix(".png"), bbox_inches="tight", dpi=200)
    plt.close(fig)
    print(out)
    for assay in ("scrna", "seaad"):
        for label, got in d[assay].items():
            print(assay, label, {k: round(sum(v) / len(v), 3) for k, v in got.items()})


if __name__ == "__main__":
    main()
