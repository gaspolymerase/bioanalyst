"""Built-in styles read off the user's example figures (figstyle.BUILTIN_STYLES): the rendering features they need
(open circles, a tint fill under an edge, median and quartile lines inside violins, bars with paired lines, stacked
histograms, a white-to-red map, stars with "n.s." over plain bracket lines), the violin's small-n warning, the
styles listed and applied, and engine A (figmatch.py) on generated figures in those looks and, when the folder is
there, on the user's own example crops. Stored numbers never change.

The example figures are a published paper's: they are never copied into the repository, and the real-crop test
skips when ~/Code/cs2680-scratch/style-examples is absent."""

import io
import json
from pathlib import Path

import numpy as np
import pytest

from benchanalyst import figedits as E
from benchanalyst import figmatch as FM
from benchanalyst import figstyle as FS
from benchanalyst import figures as F
from benchanalyst import tools as T
from test_phase2 import finished  # noqa: F401 - the finished-analysis fixture

PID = "flow_pct_cd4_of_live"
EXAMPLES = Path.home() / "Code" / "cs2680-scratch" / "style-examples"
WIDE = {"WT": [3, 12, 14, 16, 18, 19, 21, 0.5], "KO": [8, 11, 13, 15, 17, 20, 24, 26, 30]}


def _run(tmp_path, groups=None, subject=False, name="run"):
    groups = groups or WIDE
    d = tmp_path / name
    d.mkdir()
    ws = T.Workspace(tmp_path, d)
    for g, xs in groups.items():
        for i, x in enumerate(xs):
            ws.store.number(f"flow/metric/pct_cd4_of_live/{g}{i}", x, "%", "pct_cd4_of_live")
            ws.conditions[f"{g}{i}"] = {"genotype": g, **({"mouse": f"m{i}"} if subject else {})}
    text, err = T.execute(ws, "compare_groups", {"name": "pct_cd4_of_live", "value_id": "flow/metric/pct_cd4_of_live/{sample}",
                                                 "group_field": "genotype", "design": "two_group", "order": list(groups)})
    assert not err, text
    ws.store.save()
    (d / "recipe.json").write_text(json.dumps({"conditions": ws.conditions}))
    return d


def _stored(d):
    items = json.loads((d / "artifacts.json").read_text())
    items = items.get("items", items) if isinstance(items, dict) else items
    rows = items.values() if isinstance(items, dict) else items
    return {x["id"]: x["value"] for x in rows if x.get("kind") == "number"}


def _style(d, slug, extra=None):
    m = F.build(d)
    ed, notes = FS.apply_style(FS.builtin_style(slug), E.load(d), None, m["panels"])
    for k, v in (extra or {}).items():
        ed[k] = v
    clean, _ = E.validate(ed, {p["id"]: p for p in m["panels"]}, series=["WT", "KO"], style=m["style"])
    E.save(d, clean, slug)
    m = F.build(d)
    p = next(x for x in m["panels"] if x["id"] == PID)
    return m, p, (d / p["files"]["svg"]).read_text().lower(), notes


# ------------------------------------------------------------------ rendering features
def test_open_circles_tint_fill_and_lines_inside_violins(tmp_path):
    d = _run(tmp_path)
    before = _stored(d)
    m, p, svg, notes = _style(d, "builtin-violin-open-grey-blue")
    assert p["meta"]["form"] == "violin"
    assert "fill: #ffffff; stroke: #4e80bc" in svg and "fill: #ffffff; stroke: #000000" in svg    # open circles
    assert "fill: #8babd3; stroke: #4e80bc" in svg and "fill: #d4d4d4; stroke: #000000" in svg    # tint + edge
    assert svg.count("stroke-dasharray") >= 6                         # a median and two quartiles per violin
    assert "n.s." in [e["text"] for e in p["elements"]]                # stars with n.s. (P = 0.16 here)
    leg = p["legend"]
    assert leg.startswith("CD4 (% of live). Open circles, individual samples (n = 8 WT, 9 KO); violins, kernel "
                          "density estimate; dashed line, median; dotted lines, quartiles.")
    assert "error bars" not in leg and "n.s., not significant" in leg
    assert p["checks"] == [{"ok": False, "warn": True, "key": "violin", "text": "violin with n = 8–9 per group: the "
                            "shape is drawn from few points; the dots show the data"}]
    assert any("from your example figures" in n for n in notes)
    assert _stored(d) == before                                        # stored numbers never change
    # every detail is opt-in: the defaults draw as before
    E.save(d, E.empty(), "reset")
    p2 = next(x for x in F.build(d)["panels"] if x["id"] == PID)
    assert p2["legend"].startswith("CD4 (% of live). Dots, individual samples (n = 8 WT, 9 KO); line, mean; error bars, SD.")
    assert "stroke-dasharray" not in (d / p2["files"]["svg"]).read_text() and p2["checks"] == []


def test_bars_with_paired_lines_from_a_subject_column(tmp_path):
    d = _run(tmp_path, {"WT": [92, 95, 94], "KO": [30, 2, 28]}, subject=True)
    m, p, svg, _ = _style(d, "builtin-bars-paired-greens")
    assert p["meta"]["form"] == "bar" and p["meta"]["paired"]
    assert "fill: #05be78; stroke: #078195" in svg and "fill: #b0e1b7; stroke: #22b573" in svg     # solid bars
    assert svg.count("fill: none; stroke: #006837") == 3               # one dark green line per mouse
    assert "Lines join the samples of the same mouse" in p["legend"] and "bars, mean." in p["legend"]
    assert any(c["key"] == "pairs" and "unpaired" in c["text"] for c in p["checks"])  # the test is Welch's


def test_paired_lines_without_a_subject_column_say_so_and_stay_unpaired(tmp_path):
    d = _run(tmp_path, {"WT": [92, 95, 94], "KO": [30, 2, 28]})
    m, p, svg, _ = _style(d, "builtin-bars-paired-greens")
    assert not p["meta"]["paired"] and "fill: none; stroke: #006837" not in svg
    assert any(c["key"] == "pairs" and "no subject or pair column" in c["text"] and c.get("warn") for c in p["checks"])
    assert "Lines join" not in p["legend"]
    rows = FS.preset_checks(FS.preset("cell"), {"height_mm": 50}, [7], [0.5], ["A"], "ex_greens_bar",
                            [{"letter": "A", "checks": p["checks"]}])
    assert any(r.get("warn") and "pair column" in r["text"] for r in rows)


def test_violin_at_small_n_warns_and_below_three_is_refused(tmp_path):
    d = _run(tmp_path, {"WT": [10, 11, 12, 13, 15], "KO": [20, 21, 23, 22, 25]})
    F.build(d)
    m, p, _, _ = _style(d, "builtin-violin-open-grey-blue")
    assert p["meta"]["form"] == "violin"
    assert p["checks"][0]["text"] == "violin with n = 5 per group: the shape is drawn from few points; the dots show the data"
    small = _run(tmp_path, {"WT": [1, 2], "KO": [3, 4, 5]}, name="small")
    m, p, _, _ = _style(small, "builtin-violin-open-grey-blue")
    assert p["meta"]["form"] == "dots"
    assert "violin asked for, but a violin needs n ≥ 3 per group (smallest group: n = 2)" in p["checks"][0]["text"]


def test_white_red_map_and_example_palettes():
    import matplotlib
    F.register_maps()
    lo = matplotlib.colormaps["ba_white_red"](0.0)
    assert "#%02X%02X%02X" % tuple(int(round(v * 255)) for v in lo[:3]) == "#FFF6F1"
    assert "white_red" in FS.CONTINUOUS and E.validate({"continuous": "white_red"})[0]["continuous"] == "white_red"
    for k in ("ex_grey_blue", "ex_greens_violin", "ex_greens_bar", "ex_hist"):
        assert k in FS.CATEGORICAL and FS.PALETTES[k]["from_examples"]
        assert E.palette_check({str(i): c for i, c in enumerate(FS.PALETTES[k]["colors"])})["ok"], k
    roles = FS.palette_roles("ex_grey_blue")
    assert roles[1] == {"color": "#4E80BC", "fill": "#8BABD3", "edge": "#4E80BC", "mark": "#4E80BC"}
    edited = FS.palette_roles("ex_grey_blue", ["#000000", "#CC0000"])     # a changed colour takes its own tint
    assert edited[1]["fill"] == FS.tint("#CC0000") and edited[0]["fill"] == "#D4D4D4"


def test_builtin_styles_listed_and_applied(finished):  # noqa: F811
    c, jid = finished.c, finished.jid
    styles = c.get("/api/figure-styles").json()["styles"]
    built = [s for s in styles if s.get("builtin")]
    assert [s["slug"] for s in built] == [s["slug"] for s in FS.BUILTIN_STYLES]
    assert all(s["provenance"] == ("from your example figures" if s["examples"] else FS.JOURNAL_PROVENANCE)
               and s["keywords"] for s in built)
    assert built[0]["name"] == "Violin, open dots · grey vs blue"
    st = c.post(f"/api/runs/{jid}/figure-styles/builtin-violin-open-grey-blue/apply").json()
    assert st["edits"]["palette"] == "ex_grey_blue" and st["edits"]["show_as"] == {"*": "violin"}
    assert st["edits"]["details"]["*"]["point_fill"] == "open" and st["match_notes"]
    assert any(r["text"].startswith("Style “Violin, open dots · grey vs blue”") for r in st["check"])
    st = c.post(f"/api/runs/{jid}/figure-styles/builtin-bars-paired-greens/apply").json()
    assert st["edits"]["details"]["*"]["pairs"] == "lines" and "violin_lines" not in st["edits"]["details"]["*"]
    # this analysis records no groups (one bar per sample): the two-colour palette repeats, and says so
    assert any("colours repeat" in n for n in st["match_notes"])
    st = c.post(f"/api/runs/{jid}/figure-styles/builtin-feature-white-red/apply").json()
    assert st["edits"]["continuous"] == "white_red"
    assert c.post(f"/api/runs/{jid}/figure-styles/builtin-nope/apply").status_code == 404
    hist = c.post(f"/api/runs/{jid}/figure-styles/builtin-hist-stack/apply").json()
    assert hist["edits"]["details"]["*"]["hist_layout"] == "stacked"
    # the inspector renders the new controls from the details schema
    sysd = c.get("/api/figure-system").json()
    assert sysd["details"]["point_fill"]["section"] == "points" and sysd["details"]["ns_text"]["section"] == "errors"


def test_histogram_stack_rows_fills_and_highlight(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from types import SimpleNamespace

    from benchanalyst import figpanels
    rng = np.random.default_rng(0)
    mu = {"a": 3.0, "b": 4.5, "c": 6.0}
    smp = SimpleNamespace(pnn=["FSC-A", "FL1-A"], pns=["", "CD103 FITC"])
    fs = SimpleNamespace(samples={"a": smp, "b": smp, "c": smp}, panel={},
                         _values=lambda s, xi, par: rng.normal(mu[s], 0.8, 4000))
    gate = {"rules": [{"channel": "FL1-A"}], "thresholds": {}}
    style = F.resolve_preset({**F.DEFAULT_STYLE, "palette": "ex_hist"}, "cell")
    det = {**FS.details_for({}, "flow_histogram"), "hist_layout": "stacked", "hist_highlight": "last"}
    with plt.rc_context(F.pub_rc(style)):
        p = figpanels._histogram_stack(None, fs, gate, ("pct_x", "X"), "Live", 1, [("WT", ["a"]), ("KO", ["b"]),
                                       ("HET", ["c"])], F.palette_of(style), ["WT", "KO", "HET"], style, tmp_path,
                                       "flow_histogram", det, 0.0, 9.0, "genotype")
    svg = next(tmp_path.glob("flow_histogram.svg")).read_text().lower()
    assert "#f5f5f5" in svg and "#7a7a7a" in svg                   # the reference row: grey line (repaired), light fill
    assert "#b0e1b7" in svg and "#22b573" in svg                   # a green row
    assert "#fbd4a5" in svg and "#f05a24" in svg                   # the highlighted (last) row in orange
    assert all(f">{g}<" in svg or g.lower() in svg for g in ("wt", "ko", "het"))
    assert "stacked as offset rows" in p["legend"] and "The last row is highlighted." in p["legend"]
    assert F.PANEL_META["flow_histogram"]["stacked"]


# ------------------------------------------------------------------ engine A on generated figures in these looks
def _png(fig):
    import matplotlib.pyplot as plt
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def _violin_look(open_pts=True, seed=0):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rng = np.random.default_rng(seed)
    data = [np.r_[0, rng.normal(14, 4, 12)], np.r_[0.5, rng.normal(17, 5, 14)]]   # one point on the axis
    fig, ax = plt.subplots(figsize=(2.0, 2.4), dpi=150)
    parts = ax.violinplot(data, positions=[0, 1], widths=0.8, showextrema=False)
    for b, f, e in zip(parts["bodies"], ["#D4D4D4", "#8BABD3"], ["#000000", "#4E80BC"]):
        b.set_facecolor(f)
        b.set_edgecolor(e)
        b.set_alpha(1)
        b.set_linewidth(1.2)
    for i, (v, e) in enumerate(zip(data, ["#000000", "#4E80BC"])):
        ax.scatter(i + rng.uniform(-0.15, 0.15, len(v)), v, s=30, facecolors="white" if open_pts else e,
                   edgecolors=e, linewidths=1.2, zorder=3)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_xticks([0, 1], ["CTRL", "KO"])
    ax.set_ylim(0, 30)
    fig.tight_layout()
    return _png(fig)


def test_engine_a_reads_the_violin_open_circle_look():
    card = FM.analyze(_violin_look())
    assert card["chart_type"]["value"] == "violin" and card["open_points"] is True
    assert card["palette"]["key"] == "ex_grey_blue" and card["palette"]["matched"]
    assert card["group_colours"][0].get("grey") and card["group_colours"][-1]["hex"].startswith("#")
    assert card["spines"] == "open" and card["grid"] is False      # points on the x axis do not hide it
    assert card["suggested_style"]["slug"] == "builtin-violin-open-grey-blue"
    ed, _ = FM.to_edits(card, E.empty(), "*", ["WT", "KO"], "cell")
    assert ed["show_as"]["*"] == "violin" and ed["details"]["*"]["point_fill"] == "open"
    assert ed["details"]["*"]["shape_fill"] == "tint" and ed["palette"] == "ex_grey_blue"
    solid = FM.analyze(_violin_look(open_pts=False))
    assert not solid["open_points"] and solid["chart_type"]["value"] == "violin"    # never called open


def test_engine_a_reads_stacked_histograms_paired_bars_and_a_colour_scale():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x = np.linspace(0, 10, 200)
    fig, ax = plt.subplots(figsize=(2.2, 2.4), dpi=150)
    for k, (mu, f, e) in enumerate([(3, "#F5F5F5", "#9A9A9A"), (5, "#B0E1B7", "#22B573"), (7, "#FBD4A5", "#F05A24")]):
        y = np.exp(-(x - mu) ** 2 / 0.8) * 0.85
        base = 2 - k
        ax.fill_between(x, base, base + y, color=f)
        ax.plot(x, base + y, color=e, lw=1)
        ax.axhline(base, color="#A6A6A6", lw=0.8)
    ax.set_yticks([])
    hist = FM.analyze(_png(fig))
    assert hist["chart_type"]["value"] == "histogram" and hist["chart_type"]["histogram_rows"] >= 2
    assert hist["spines"] == "box"
    ed, notes = FM.to_edits(hist, E.empty(), "*", ["WT", "KO"], "cell")
    assert ed["details"]["*"]["hist_layout"] == "stacked" and not ed["show_as"]

    fig, ax = plt.subplots(figsize=(2.0, 2.4), dpi=150)
    ax.bar([0, 1], [93, 20], width=0.6, color=["#05BE78", "#B0E1B7"], edgecolor=["#078195", "#22B573"], lw=1.2)
    for a, b in ([95, 30], [92, 2], [94, 28]):
        ax.plot([0, 1], [a, b], color="#006837", lw=1.2, zorder=2)
        ax.scatter([0, 1], [a, b], s=30, facecolors="white", edgecolors="#006837", zorder=3)
    ax.spines[["top", "right"]].set_visible(False)
    bars = FM.analyze(_png(fig))
    assert bars["chart_type"]["value"] == "bar" and bars["palette"]["key"] == "ex_greens_bar"
    assert bars["suggested_style"]["slug"] == "builtin-bars-paired-greens"

    rng = np.random.default_rng(3)
    fig, ax = plt.subplots(figsize=(2.4, 2.4), dpi=150)
    pts = rng.normal(0, 1, (1500, 2))
    ax.scatter(pts[:, 0], pts[:, 1], c=np.exp(-np.hypot(*pts.T)), cmap=matplotlib.colormaps["Reds"], s=6, lw=0)
    ax.axis("off")
    feat = FM.analyze(_png(fig))
    assert feat["continuous"]["key"] == "white_red" and feat["spines"] is None
    assert feat["suggested_style"]["slug"] == "builtin-feature-white-red"
    ed, notes = FM.to_edits(feat, E.empty(), "*", ["WT", "KO"], "cell")
    assert ed["continuous"] == "white_red" and not ed["show_as"]       # no axes: "Show data as" is left alone
    assert any("no axes found" in n for n in notes)


# ------------------------------------------------------------------ engine A on the user's own example crops
CROP_KIND = {"violin_open_dots": "violin", "bar_paired": "bar", "histogram_stack": "histogram"}
S1_CROPS = ("r_B_violin_ns", "r_C_violin_stars", "r_D_violin", "i_B_violin", "i_F_violin")


@pytest.mark.skipif(not (EXAMPLES / "examples.json").exists(), reason="the user's example figures are not here")
def test_engine_a_on_the_real_example_crops():
    ex = json.loads((EXAMPLES / "examples.json").read_text())
    got = {n: FM.analyze((EXAMPLES / f"{n}.png").read_bytes()) for n in ex if (EXAMPLES / f"{n}.png").exists()}
    typed = [n for n in got if ex[n]["kind"] in CROP_KIND]
    right = [n for n in typed if got[n]["chart_type"]["value"] == CROP_KIND[ex[n]["kind"]]]
    assert len(right) == len(typed), {n: got[n]["chart_type"]["value"] for n in typed if n not in right}
    for n in S1_CROPS:                                  # the grey vs blue violins: S1's look
        assert got[n]["palette"]["key"] == "ex_grey_blue", n
        assert got[n]["suggested_style"]["slug"] == "builtin-violin-open-grey-blue", n
    assert got["r_B_violin_ns"]["open_points"] and got["i_F_violin"]["open_points"]
    single = [n for n in typed if ex[n]["kind"] != "histogram_stack"]
    assert all(got[n]["spines"] == "open" and got[n]["grid"] is False for n in single)
    assert all(got[n]["background_white"] for n in got)
    assert got["r_G_histograms"]["suggested_style"]["slug"] == "builtin-hist-stack"
    assert got["i_E_umap_features"]["continuous"]["key"] == "white_red"
