"""Example figures in known styles for "match an example figure" (figmatch.py): matplotlib figures drawn the way
papers draw them, each with the truth it was drawn with (palette, chart type, spines, gridlines, aspect,
background). Deterministic; generated at test time (tests/test_figure_system.py) and by accuracy() for the report.

    make_examples(out_dir, n=36) -> [(png path, truth dict)]
    accuracy(examples) -> {attribute: (correct, total)}, rows
"""

from pathlib import Path

import numpy as np

PALETTES = ["colorblind", "tol_bright", "tol_vibrant", "muted", "tol_high_contrast", "npg"]
CHARTS = ["bar", "box", "dots", "violin", "line"]
ASPECTS = [0.62, 0.75, 0.9]


def _colors(key, k):
    from benchanalyst import figstyle as FS
    return FS.PALETTES[key]["colors"][:k]


def make_examples(out_dir, n=36):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        rng = np.random.default_rng(100 + i)
        pal = PALETTES[i % len(PALETTES)]
        chart = CHARTS[(i // 2) % len(CHARTS)]
        spines = "box" if (i // 3) % 2 else "open"
        grid = (i % 4) == 1
        aspect = ASPECTS[(i // 5) % len(ASPECTS)]
        bg = "#F2F2F2" if i % 7 == 3 else "#FFFFFF"
        k = 3 if pal == "tol_high_contrast" else 3 + (i % 2)
        cols = _colors(pal, k)
        with plt.rc_context({"font.size": 9, "axes.linewidth": 1.0}):
            fig, ax = plt.subplots(figsize=(3.6, 3.6 * aspect), dpi=150)
            fig.patch.set_facecolor(bg)
            ax.set_facecolor(bg)
            data = [rng.normal(40 + 12 * j, 6, 12) for j in range(k)]
            alpha = 0.55 if i % 3 else 1.0
            if chart == "bar":
                for j, (d, c) in enumerate(zip(data, cols)):
                    ax.bar(j, d.mean(), color=c, alpha=alpha, edgecolor=c, width=0.6)
                    ax.scatter(j + rng.uniform(-0.12, 0.12, len(d)), d, s=8, color="black", zorder=3)
            elif chart == "box":
                bp = ax.boxplot(data, positions=range(k), widths=0.5, patch_artist=True, showfliers=False)
                for b, c in zip(bp["boxes"], cols):
                    b.set_facecolor(c)
                    b.set_alpha(alpha)
                for m in bp["medians"]:
                    m.set_color("black")
            elif chart == "dots":
                for j, (d, c) in enumerate(zip(data, cols)):
                    ax.scatter(j + rng.uniform(-0.15, 0.15, len(d)), d, s=16, color=c, zorder=3)
                    ax.hlines(d.mean(), j - 0.25, j + 0.25, color="black", lw=1.2)
            elif chart == "violin":
                parts = ax.violinplot(data, positions=range(k), widths=0.7, showextrema=False)
                for b, c in zip(parts["bodies"], cols):
                    b.set_facecolor(c)
                    b.set_edgecolor(c)
                    b.set_alpha(max(alpha, 0.6))
            else:
                x = np.arange(6)
                for j, c in enumerate(cols):
                    ax.plot(x, 20 + 8 * j + 5 * np.sqrt(x) * (j + 1) + rng.normal(0, 1, 6), color=c, lw=1.6,
                            marker="o", ms=3)
            if chart != "line":
                ax.set_xticks(range(k), [f"G{j + 1}" for j in range(k)])
            if spines == "open":
                ax.spines[["top", "right"]].set_visible(False)
            if grid:
                ax.grid(axis="y", color="#C8C8C8", lw=0.8)
                ax.set_axisbelow(True)
            ax.set_ylabel("Value (a.u.)")
            fig.tight_layout()
            p = out_dir / f"example_{i:02d}_{pal}_{chart}.png"
            fig.savefig(p, facecolor=bg)
            plt.close(fig)
        out.append((p, {"palette": pal, "chart_type": chart, "spines": spines, "grid": grid, "aspect": aspect,
                        "background_white": bg == "#FFFFFF"}))
    return out


def accuracy(examples):
    """Per-attribute accuracy of figmatch.analyze on the examples, and one row per example."""
    from benchanalyst import figmatch
    tally = {k: [0, 0] for k in ("palette", "spines", "grid", "chart_type", "background", "aspect")}
    rows = []
    for path, truth in examples:
        card = figmatch.analyze(Path(path).read_bytes())
        got = {"palette": (card["palette"] or {}).get("key"), "spines": card["spines"], "grid": card["grid"],
               "chart_type": card["chart_type"]["value"], "background": card["background_white"],
               "aspect": card["aspect"]}
        ok = {"palette": got["palette"] == truth["palette"], "spines": got["spines"] == truth["spines"],
              "grid": got["grid"] == truth["grid"], "chart_type": got["chart_type"] == truth["chart_type"],
              "background": got["background"] == truth["background_white"],
              "aspect": got["aspect"] is not None and abs(got["aspect"] - truth["aspect"]) / truth["aspect"] < 0.25}
        for k, v in ok.items():
            tally[k][0] += int(v)
            tally[k][1] += 1
        rows.append({"file": Path(path).name, "truth": truth, "got": got, "ok": ok})
    return {k: tuple(v) for k, v in tally.items()}, rows
