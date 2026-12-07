"""A layout read off a multi-panel example figure (figgrid.py) and put on this analysis's page (figlayouts.from_grid):
rows of panels and their relative widths from whitespace gutters and the panel letters (no OCR), on matplotlib
figures drawn with known grids and, when the user's example pages are present, on those. The user confirms a
preview before it is applied; nothing of the example's content enters the figure."""

import io
import json
from pathlib import Path

import numpy as np
import pytest

from benchanalyst import figedits as E
from benchanalyst import figgrid as G
from benchanalyst import figlayouts as FL
from benchanalyst import figmatch as FM
from benchanalyst import figures as F
from test_figure_system import _run
from test_phase2 import finished  # noqa: F401 - the finished-analysis fixture

EXAMPLES = Path.home() / "Code" / "cs2680-scratch" / "style-examples"


def _grid_figure(rows, letters=True, cut_top=0, seed=0):
    """A figure with rows of panels of known widths, each a small scatter plot with axis titles and a bold capital
    letter at its top left; returns (image, truth). truth: each row's panel shares as drawn, from one letter to the
    next and the last to the row's right edge. cut_top: pixels cut off the top (a screenshot that cut the first
    letters)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image
    rng = np.random.default_rng(seed)
    fig = plt.figure(figsize=(7.2, 2.6 * len(rows)), dpi=120)
    gs = fig.add_gridspec(len(rows), 1, hspace=0.65, left=0.1, right=0.97, top=1 - 0.28 / len(rows),
                          bottom=0.22 / len(rows))
    k, truth = 0, []
    for r, widths in enumerate(rows):
        sub = gs[r].subgridspec(1, len(widths), width_ratios=widths, wspace=0.7)
        xs = []
        for c in range(len(widths)):
            ax = fig.add_subplot(sub[0, c])
            ax.scatter(rng.normal(0, 1, 30), rng.normal(0, 1, 30), s=8, color="#4E80BC")
            ax.set_xlabel("Dose (µM)")
            ax.set_ylabel("Signal")
            ax.spines[["top", "right"]].set_visible(False)
            pos = ax.get_position()
            xs.append(pos.x0 - 0.075)
            if letters:
                fig.text(pos.x0 - 0.075, pos.y1 + 0.06 / len(rows), chr(65 + k), fontsize=15, fontweight="bold",
                         va="bottom")
            k += 1
        ends = xs[1:] + [pos.x1 + 0.005]
        truth.append([(e - x) / (ends[-1] - xs[0]) for x, e in zip(xs, ends)])
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    a = np.asarray(Image.open(buf).convert("RGB"), float) / 255
    return a[cut_top:], truth


def _close(got, want, tol):
    return len(got) == len(want) and all(len(g) == len(w) and all(abs(x - y) <= tol for x, y in zip(g, w))
                                         for g, w in zip(got, want))


def _shares(rows):
    return [[w / sum(r) for w in r] for r in rows]


@pytest.mark.parametrize("rows", [[[1, 1, 1], [2, 1]], [[1, 2], [1, 1, 1], [3, 2]], [[1, 1], [1, 1]]])
def test_rows_and_widths_from_panel_letters(rows):
    a, truth = _grid_figure(rows)
    g = G.detect(a)
    assert g and g["counts"] == [len(r) for r in rows] and g["letters"] == "found"
    assert _close(g["widths"], truth, 0.03), (g["widths"], truth)
    assert g["text"].startswith(f"{len(rows)} rows (")
    assert [p["letter"] for r in g["rows"] for p in r["panels"]][:3] == ["A", "B", "C"]


def test_rows_and_widths_from_gutters_without_letters():
    rows = [[1, 1, 1], [2, 1]]
    a, truth = _grid_figure(rows, letters=False)
    g = G.detect(a)
    assert g and g["counts"] == [3, 2] and g["letters"] == "none"
    assert _close(g["widths"], _shares(rows), 0.1), g["widths"]          # split mid-gutter, not at the letters


def test_letters_cut_off_at_the_top_still_give_the_first_row():
    rows = [[1, 1, 1], [1, 1]]
    full, _ = _grid_figure(rows)
    top = int(np.where((full.mean(-1) < 0.35).any(1))[0][0])          # the first letters' top
    g = G.detect(_grid_figure(rows, cut_top=top + 6)[0])
    assert g and g["counts"] == [3, 2], g and g["text"]


def test_a_single_plot_is_no_layout():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(2.4, 2.4), dpi=150)
    ax.scatter([0, 1, 2], [1, 3, 2])
    ax.set_ylabel("A long axis title (units)")
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    assert G.detect(FM._load(buf.getvalue())) is None
    card = FM.analyze(buf.getvalue())
    assert "layout" not in card


def test_layout_from_an_example_on_this_analysis(tmp_path):
    d = _run(tmp_path, metrics=("pct_cd4_of_live", "pct_cd8_of_live"))
    m = F.build(d)
    # one row of two: this analysis's own "small multiples" layout has the same rows
    ed, prev = FL.from_grid(m, {"widths": [[0.5, 0.5]]}, E.load(d), "cell")
    assert prev["template"] and prev["template"].startswith("Groups B") and prev["counts"] == [2]
    # three rows (3 · 2 · 2): a custom page with the example's widths, filled in order; the rest are notes
    ed, prev = FL.from_grid(m, {"widths": [[0.21, 0.42, 0.37], [0.52, 0.48], [0.48, 0.52]]}, E.load(d), "cell")
    assert prev["template"] is None and ed["layout_template"] == "from_example"
    cells = ed["layout"]["panels"]
    assert [c["id"] for c in cells] == ["flow_pct_cd4_of_live", "flow_pct_cd8_of_live"]
    assert cells[0]["w_mm"] == 35.0 and cells[1]["w_mm"] > cells[0]["w_mm"]     # 0.21 of the page is under 35 mm
    assert [x["label"] for x in ed["layout"]["missing"]] == ["panel C"]
    assert any("row 2 is left out" in n or "row 3 is left out" in n for n in prev["notes"])
    clean, _ = E.validate(ed, {p["id"]: p for p in m["panels"]}, style=m["style"])
    E.save(d, clean, "layout from an example")
    page = F.editor_page(d, F.build(d))
    assert [c["id"] for c in page["cells"]] == ["flow_pct_cd4_of_live", "flow_pct_cd8_of_live"]
    assert page["template"] == "from_example" and page["cells"][1]["x_mm"] > page["cells"][0]["x_mm"]
    with pytest.raises(ValueError, match="1 to 8 rows"):
        FL.from_grid(m, {"widths": []}, E.load(d))
    with pytest.raises(ValueError, match="positive"):
        FL.from_grid(m, {"widths": [[0.5, -1]]}, E.load(d))


def test_layout_endpoint_previews_then_applies(finished):  # noqa: F811
    c, jid = finished.c, finished.jid
    grid = {"widths": [[0.21, 0.42, 0.37], [0.52, 0.48], [0.48, 0.52]], "counts": [3, 2, 2]}
    before = c.get(f"/api/runs/{jid}/figure-editor").json()["history"]["current"]
    prev = c.post(f"/api/runs/{jid}/figure-layout/from-example", json={"grid": grid}).json()["preview"]
    assert prev["text"] == "3 rows (3 · 2 · 2 panels)" and prev["rows"]
    assert c.get(f"/api/runs/{jid}/figure-editor").json()["history"]["current"] == before     # a preview saves nothing
    st = c.post(f"/api/runs/{jid}/figure-layout/from-example", json={"grid": grid, "apply": True}).json()
    assert st["page"]["template"] == "from_example" and st["history"]["current"] == before + 1
    placed = [x["id"] for x in st["page"]["cells"]]
    assert placed[0] == prev["rows"][0][0]["id"] and len(placed) >= 3            # layout panels fill the slots too
    assert c.post(f"/api/runs/{jid}/figure-layout/from-example", json={"grid": {"widths": "x"}}).status_code == 400
    st = c.post(f"/api/runs/{jid}/figure-edits/undo").json()
    assert st["page"].get("template") != "from_example"


# ------------------------------------------------------------------ the user's own example pages
REFERENCE = {   # relative widths read by hand off the pages (panel letter to panel letter, the last to the content)
    "fig_trm_recruitment_full": [[0.206, 0.420, 0.374], [0.525, 0.475], [0.482, 0.518]],
    "fig_trm_inhibition_full": [[0.135, 0.446, 0.418], [0.479, 0.521], [0.588, 0.412]],
}
REFERENCE["r_layout_full"] = REFERENCE["fig_trm_recruitment_full"]
REFERENCE["i_layout_full"] = REFERENCE["fig_trm_inhibition_full"]


@pytest.mark.skipif(not (EXAMPLES / "examples.json").exists(), reason="the user's example figures are not here")
@pytest.mark.parametrize("name", sorted(REFERENCE))
def test_layout_of_the_real_example_pages(name):
    raw = (EXAMPLES / f"{name}.png").read_bytes()
    g = G.detect(FM._load(raw, max_side=G.MAX_SIDE))
    assert g["counts"] == [3, 2, 2], g["text"]                  # [A, B, C], [D, E], [F, G]
    assert _close(g["widths"], REFERENCE[name], 0.02), g["widths"]
    if name.endswith("layout_full"):
        card = FM.analyze(raw)
        assert card["layout"]["text"] == "3 rows (3 · 2 · 2 panels)" and card["multi_panel"]
        ed, notes = FM.to_edits(card, E.empty(), "*", ["WT", "KO"], "cell")
        assert not ed.get("palette") and any("multi-panel" in n for n in notes)
    assert json.loads(json.dumps(g)) == g
