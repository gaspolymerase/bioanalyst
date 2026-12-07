"""Poster figures drawn from the result files (no numbers typed in by hand).

    .venv/bin/python docs/poster/make_figures.py

Reads the round-2 confirmatory per-task means (results/2026-12-03-confirmatory-r2/stats/tasks.csv, local, not in
git) and writes docs/poster/fig_round2.svg: one dot per task (mean of its 3 runs) for each arm, the arm's mean as a bar
with its value. Arms are told apart by position and label; colour repeats the identity.
"""

import csv
import logging
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = Path(__import__("os").environ.get("BA_RESULTS", ROOT / "results"))  # the results bundle (results/)
TASKS = RESULTS / "2026-12-03-confirmatory-r2/stats/tasks.csv"
ROUNDS = [  # (label, BenchAnalyst version, per-task means of that round; in round 3 the "SB" arm is Claude Code)
    ("Round 1", "v1.3.1", RESULTS / "2026-11-28-confirmatory/stats/tasks.csv", "CC"),
    ("Round 2", "v1.6", TASKS, "CC"),
    ("Round 3", "v1.8", RESULTS / "2026-12-04-confirmatory-r3/stats/tasks.csv", "SB"),
]

ARMS = [
    ("BA", "Bench-\nAnalyst", "#2a78d6"),
    ("SB", "Plain\nsandbox", "#eb6834"),
    ("BI", "Biomni\nA1", "#1baf7a"),
    ("CC", "Claude\nCode", None),  # the frontier reference: hollow ink dots (a 4th hue fails the CVD check)
]
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e2dc"

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
# matplotlib cannot read the app's woff2 fonts: the SVG names the font and the poster page supplies it
plt.rcParams.update({
    "font.family": ["Instrument Sans", "Helvetica Neue", "Arial", "sans-serif"],
    "svg.fonttype": "none",
    "font.size": 17,
    "axes.edgecolor": INK2,
    "axes.labelcolor": INK,
    "xtick.color": INK,
    "ytick.color": INK2,
})


def load():
    data = defaultdict(lambda: defaultdict(dict))
    with TASKS.open() as fh:
        for row in csv.DictReader(fh):
            data[row["assay"]][row["arm"]][row["task"]] = float(row["score"])
    return data


def panel(ax, per_arm, title, ylabel, ylim, note, fmt):
    for i, (arm, label, color) in enumerate(ARMS):
        vals = sorted(per_arm[arm].values())
        n = len(vals)
        xs = [i + (k - (n - 1) / 2) * 0.035 for k in range(n)]
        if color:
            ax.scatter(xs, vals, s=110, color=color, edgecolor="white", linewidth=1.5, zorder=3)
        else:
            ax.scatter(xs, vals, s=95, facecolor="white", edgecolor=INK2, linewidth=2, zorder=3)
        mean = sum(vals) / n
        ax.plot([i - 0.3, i + 0.3], [mean, mean], color=INK, linewidth=3, zorder=4, solid_capstyle="round")
        ax.text(i + 0.33, mean, fmt.format(mean), va="center", ha="left", fontsize=18, color=INK,
                fontweight="bold" if arm == "BA" else "normal")
    ax.set_xticks(range(len(ARMS)), [a[1] for a in ARMS], fontsize=17)
    ax.set_xlim(-0.55, len(ARMS) - 0.2)
    ax.set_ylim(*ylim)
    ax.set_title(title, loc="left", fontsize=19, fontweight="bold", color=INK, pad=12)
    ax.set_ylabel(ylabel, fontsize=16)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color(GRID)
    ax.tick_params(axis="x", length=0, pad=8)
    ax.tick_params(axis="y", length=0)
    ax.text(0, -0.33, note, transform=ax.transAxes, fontsize=15, color=INK2, va="top")


def crop_provenance():
    """The results view with its stored-value inspector, cropped from the app screenshot to the part a poster reader
    needs: the main finding with its highlighted number, and the panel showing that number's stored value."""
    from PIL import Image

    src = ROOT / "desktop/screenshots/redesign/results-inspector-light.png"
    out = HERE / "provenance-crop.png"
    if not src.exists():          # the app screenshots are not in the release repository; the crop is kept as drawn
        print("skipped (no app screenshot):", out)
        return
    from PIL import ImageDraw

    img = Image.open(src).convert("RGB").crop((640, 130, 2880, 1230))
    # the tab bar and the run's date above the finding card are not needed: blank them, keep the inspector beside them
    ImageDraw.Draw(img).rectangle((0, 0, 1512, 232), fill="white")
    img.save(out, optimize=True)
    print(out)


def load_scrna(path, cc_arm):
    ba, cc = {}, {}
    with path.open() as fh:
        for row in csv.DictReader(fh):
            if row["assay"] != "scrna":
                continue
            if row["arm"] == "BA":
                ba[row["task"]] = float(row["score"])
            elif row["arm"] == cc_arm:
                cc[row["task"]] = float(row["score"])
    assert ba.keys() == cc.keys() and len(ba) == 10, path
    return ba, cc


def latest():
    """Round 3, the newest registered test, with the newest BenchAnalyst (eval-v1.8-rc1) against Claude Code:
    each fresh dataset as a pair of dots, and beside it the mean of every round."""
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(11, 7.4), gridspec_kw={"width_ratios": [2.0, 1]})
    ba, cc = load_scrna(ROUNDS[2][2], ROUNDS[2][3])
    order = sorted(ba, key=lambda t: ba[t] - cc[t])
    for y, t in enumerate(order):
        ax.plot([ba[t], cc[t]], [y, y], color=GRID, linewidth=4, zorder=1, solid_capstyle="round")
        ax.scatter(cc[t], y, s=130, facecolor="white", edgecolor=INK2, linewidth=2.2, zorder=3)
        ax.scatter(ba[t], y, s=140, color=ARMS[0][2], edgecolor="white", linewidth=1.5, zorder=4)
    names = [t.removeprefix("r3_").replace("_", " ").replace("ofc nuclei", "cortex (OFC) nuclei") for t in order]
    ax.set_yticks(range(len(order)), names, fontsize=18)
    ax.set_ylim(-0.7, len(order) - 0.3)
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.set_xlabel("ARI vs the authors' cell types", fontsize=17)
    ax.set_title("Round 3: 10 new datasets", loc="left", fontsize=21, fontweight="bold", color=INK, pad=12)

    for y, (label, version, path, cc_arm) in enumerate(ROUNDS):
        b, c = load_scrna(path, cc_arm)
        mb, mc = sum(b.values()) / len(b), sum(c.values()) / len(c)
        ax2.plot([mb, mc], [y, y], color=GRID, linewidth=4, zorder=1, solid_capstyle="round")
        ax2.scatter(mc, y, s=130, facecolor="white", edgecolor=INK2, linewidth=2.2, zorder=3)
        ax2.scatter(mb, y, s=140, color=ARMS[0][2], edgecolor="white", linewidth=1.5, zorder=4)
        ax2.text(mb - 0.035, y, f"{mb:.3f}", ha="right", va="center", fontsize=17, color=INK, fontweight="bold")
        ax2.text(mc + 0.035, y, f"{mc:.3f}", ha="left", va="center", fontsize=17, color=INK2)
    ax2.set_yticks(range(3), [f"{r[0]}\n{r[1]}" for r in ROUNDS], fontsize=18)
    ax2.set_ylim(-0.6, 2.7)
    ax2.invert_yaxis()
    ax2.set_xlim(0.18, 0.95)
    ax2.set_xticks([0.4, 0.6, 0.8])
    ax2.set_xlabel("mean ARI", fontsize=17)
    ax2.set_title("Every round", loc="left", fontsize=21, fontweight="bold", color=INK, pad=12)
    for a in (ax, ax2):
        a.tick_params(axis="x", labelsize=16)
        a.grid(axis="x", color=GRID, linewidth=1)
        a.set_axisbelow(True)
        for side in ("top", "right", "left"):
            a.spines[side].set_visible(False)
        a.spines["bottom"].set_color(GRID)
        a.tick_params(length=0)
    handles = [
        plt.Line2D([], [], marker="o", linestyle="", markersize=12, color=ARMS[0][2], label="BenchAnalyst (local 35B)"),
        plt.Line2D([], [], marker="o", linestyle="", markersize=11, markerfacecolor="white", markeredgecolor=INK2,
                   markeredgewidth=2, label="Claude Code"),
    ]
    fig.legend(handles=handles, loc="lower left", ncol=2, frameon=False, fontsize=18, bbox_to_anchor=(0.01, 0.0))
    fig.subplots_adjust(left=0.235, right=0.985, top=0.92, bottom=0.17, wspace=0.62)
    out = HERE / "fig_latest.svg"
    fig.savefig(out, transparent=True)
    print(out)


def main():
    crop_provenance()
    latest()
    data = load()
    fig, axes = plt.subplots(1, 2, figsize=(11, 6.2))
    panel(axes[0], data["scrna"], "scRNA-seq: ARI, higher is better", "ARI vs the authors' labels",
          (0, 1.05), "10 new datasets; dot = one dataset (mean of 3 runs)", "{:.3f}")
    panel(axes[1], data["seaad"], "SEA-AD: error, lower is better",
          "median relative error vs HALO", (0, 2.1),
          "12 new donors; no per-layer table = 2.0", "{:.3f}")
    fig.subplots_adjust(left=0.075, right=0.985, top=0.9, bottom=0.29, wspace=0.28)
    out = HERE / "fig_round2.svg"
    fig.savefig(out, transparent=True)
    print(out)


if __name__ == "__main__":
    main()
