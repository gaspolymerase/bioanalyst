"""Chart types and palettes after the 2026-12-05 review of the Figures stage's style controls.

- every chart type a panel offers is drawn from its stored values on the demo analyses (flow, ELISA, qPCR,
  survival, scRNA, plate reader, as the demo server scripts them), and stored numbers never change;
- the suitability rules: what each kind of data allows, and the reason given for each type it does not;
- every categorical palette passes the dataviz validator's checks or carries a label for each one it fails (the
  Python port agrees with validate_palette.js on known palettes);
- a colour from the picker reaches the drawn figure; chart types are figure edits (versions, undo); layouts are
  unchanged by a chart type.
"""

import json
import re
import sys
from pathlib import Path

import pytest

from benchanalyst import agent
from benchanalyst import figcharts as FC
from benchanalyst import figedits as E
from benchanalyst import figlayouts as FL
from benchanalyst import figstyle as FS
from benchanalyst import figures as F
from benchanalyst import palettes as PL
from benchanalyst.agent import AgentConfig
from conftest import ScriptedClient

DEV = Path(__file__).resolve().parents[1] / "desktop" / "dev"


def _analyze(data, out, steps):
    meta = agent.analyze(data, out, AgentConfig(max_turns=40), client=ScriptedClient(steps))
    assert meta["finished"], meta
    return out


def _stored(d):
    items = json.loads((d / "artifacts.json").read_text())
    items = items.get("items", items) if isinstance(items, dict) else items
    rows = items.values() if isinstance(items, dict) else items
    return {x["id"]: x["value"] for x in rows if x.get("kind") == "number"}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """The demo analyses, scripted as the demo server scripts them: {name: (run dir, panels.json)}."""
    sys.path.insert(0, str(DEV))
    import demo_assays
    import demo_server
    import demo_survival
    from benchanalyst.synth_elisa import make_plate
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_scrna import make_dataset
    from benchanalyst.synth_survival import make_study
    base = tmp_path_factory.mktemp("charts")
    out = {}
    d = base / "flow"
    demo_server.write_flow(d, {"w1": .32, "w2": .36, "w3": .30, "k1": .55, "k2": .6, "k3": .52}, demo_server.FLOW_SHEET.format(
        title="Lung T cells", n=6, samples="w1 to k3", conds="w1-w3 WT, k1-k3 KO"), seed=21)
    conds = {s: {"genotype": "WT" if s.startswith("w") else "KO"} for s in ("w1", "w2", "w3", "k1", "k2", "k3")}
    out["flow"] = _analyze(d, base / "run_flow", demo_server.flow_steps(list(conds), "T cells: [[flow/metric/pct_t_of_live/w1]].",
                                                                         conditions=conds))
    d = base / "elisa"
    make_plate(d, seed=7, plant=("bad_replicate",), dilution=2)
    (d / "task.md").unlink(missing_ok=True)
    (d / "experiment.md").write_text(demo_server.ELISA_SHEET)
    out["elisa"] = _analyze(d, base / "run_elisa", demo_server.elisa_steps())
    d = base / "plate"
    make_task(d, seed=1, parts=("viability",))
    out["plate"] = _analyze(d, base / "run_plate", demo_assays.plate_steps())
    d = base / "qpcr"
    info = make_run(d, seed=11, plant=("outlier_well",))
    out["qpcr"] = _analyze(d, base / "run_qpcr", demo_assays.qpcr_steps({s: {"treatment": g} for s, g in info["samples"].items()}))
    d = base / "scrna"
    make_dataset(d, seed=6, n_cells=500)
    out["scrna"] = _analyze(d, base / "run_scrna", demo_assays.scrna_steps())
    d = base / "survival"
    truth = make_study(d, seed=3)
    removed = ", ".join(sorted(a for a, day in truth["removed"].items() if day is not None))
    out["survival"] = _analyze(d, base / "run_survival", demo_survival._steps(removed))
    return {k: (v, F.build(v)) for k, v in out.items()}


def _panel(meta, pid):
    return next(p for p in meta["panels"] if p["id"] == pid)


# ------------------------------------------------------------------ every offered chart type draws from the store
def test_each_chart_type_renders_from_stored_values_on_the_demo_analyses(demo):
    drawn = {}
    for name, (d, meta) in demo.items():
        before = _stored(d)
        for p in meta["panels"]:
            m = p.get("meta") or {}
            for o in m.get("charts") or []:
                if not o["ok"]:
                    continue
                got = F.build(d, edits={"show_as": {p["id"]: o["key"]}}, only=[p["id"]])
                q = next((x for x in got["panels"] if x["id"] == p["id"]), None)
                assert q is not None, (name, p["id"], o["key"])
                assert q["meta"]["chart"] == o["key"], (name, p["id"], o["key"], q["meta"].get("chart"))
                svg = (d / q["files"]["svg"]).read_text()
                assert "<path" in svg or "<use" in svg, (name, p["id"], o["key"])
                assert not q.get("overflow_pt"), (name, p["id"], o["key"], q.get("overflow_pt"))
                assert min(F.svg_font_sizes(svg)) >= F.MIN_PT - 1e-6, (name, p["id"], o["key"])
                assert len(q["legend"]) > 40, (name, p["id"], o["key"])  # a legend that says what is drawn
                drawn.setdefault(m["chart_kind"], set()).add(o["key"])
        assert _stored(d) == before, name                                 # no chart type changes a stored number
        F.build(d)
    assert {"bar", "box", "dots", "strip"} <= drawn["group"]
    assert {"km", "cuminc", "forest"} <= drawn["survival"]
    assert {"growth_mean", "spaghetti", "waterfall"} <= drawn["growth"]
    assert {"curve", "ic50"} <= drawn["dose"]
    assert {"flow_density", "flow_hist"} <= drawn["flow"]
    assert {"fc_dots", "fc_bars"} <= drawn["qpcr_genes"]
    assert {"embedding", "dotplot", "composition"} <= drawn["scrna"]


def test_demo_panels_report_their_kinds(demo):
    kinds = {name: {(p.get("meta") or {}).get("chart_kind") for p in meta["panels"]} for name, (_, meta) in demo.items()}
    assert "flow" in kinds["flow"] and "group" in kinds["flow"]
    assert "survival" in kinds["survival"] and "growth" in kinds["survival"]
    assert "dose" in kinds["plate"] and "qpcr_genes" in kinds["qpcr"] and "scrna" in kinds["scrna"]
    assert "group" in kinds["elisa"]


def test_survival_panel_types_and_the_censoring_reason(demo):
    d, meta = demo["survival"]
    km = _panel(meta, "survival_km_survival")["meta"]
    o = {x["key"]: x for x in km["charts"]}
    assert o["km"]["ok"] and o["cuminc"]["ok"] and o["forest"]["ok"]
    assert not o["survival_hist"]["ok"] and "censored animals" in o["survival_hist"]["why"]
    assert not o["survival_bar"]["ok"] and "death" in o["survival_bar"]["why"]
    got = F.build(d, edits={"show_as": {"survival_km_survival": "cuminc"}}, only=["survival_km_survival"])
    p = _panel(got, "survival_km_survival")
    assert p["title"] == "Cumulative incidence" and "1 − the Kaplan–Meier estimate" in p["legend"]
    assert any(e["text"].startswith("Cumulative incidence") for e in p["elements"])
    got = F.build(d, edits={"show_as": {"survival_km_survival": "survival_hist"}}, only=["survival_km_survival"])
    p = _panel(got, "survival_km_survival")                        # never drawn: the curve, and the check says why
    assert p["meta"]["chart"] == "km" and "censored animals" in p["checks"][0]["text"]
    g = {x["key"]: x for x in _panel(meta, "tumour_growth")["meta"]["charts"]}
    assert not g["growth_final_bar"]["ok"] and "smaller tumours" in g["growth_final_bar"]["why"]


def test_group_types_on_small_groups_say_why(demo):
    d, meta = demo["flow"]
    o = {x["key"]: x for x in _panel(meta, "flow_pct_t_of_live")["meta"]["charts"]}
    assert o["bar"]["ok"] and o["box"]["ok"] and o["strip"]["ok"]
    assert not o["histogram"]["ok"] and "15 values per group" in o["histogram"]["why"]
    assert not o["ecdf"]["ok"] and "8 values per group" in o["ecdf"]["why"]
    assert not o["superplot"]["ok"] and "nested" in o["superplot"]["why"]
    assert not o["estimation"]["ok"] and "difference" in o["estimation"]["why"]
    fl = {x["key"]: x for x in _panel(meta, "flow_gating")["meta"]["charts"]}
    assert fl["flow_hist"]["ok"] and not fl["flow_dot"]["ok"] and "two channels" in fl["flow_dot"]["why"]
    q = {x["key"]: x for x in _panel(demo["qpcr"][1], "qpcr_IL6")["meta"]["charts"]}
    assert q["bar"]["ok"] and "from 1" in q["bar"]["hint"]
    assert not q["estimation"]["ok"] and "ΔCt" in q["estimation"]["why"]
    assert not q["histogram"]["ok"] and "ratios" in q["histogram"]["why"]
    el = _panel(demo["elisa"][1], next(p["id"] for p in demo["elisa"][1]["panels"]
                                        if (p.get("meta") or {}).get("chart_kind") == "group"))["meta"]
    eo = {x["key"]: x for x in el["charts"]}
    if not el["grouped"]:                                          # one value per sample: no group summaries
        assert eo["strip"]["ok"] and not eo["box"]["ok"] and "no groups" in eo["box"]["why"]


# ------------------------------------------------------------------ the suitability rules themselves
def test_suitability_rules_and_reasons():
    o = {x["key"]: x for x in FS.form_options([25, 30], diff="")}
    assert all(o[k]["ok"] for k in ("bar", "box", "violin", "dots", "strip", "estimation", "histogram", "ecdf"))
    o = {x["key"]: x for x in FS.form_options([25, 30, 28], diff="")}
    assert not o["estimation"]["ok"] and "3 groups" in o["estimation"]["why"]
    o = {x["key"]: x for x in FS.form_options([10, 12])}
    assert not o["histogram"]["ok"] and o["ecdf"]["ok"] and not o["estimation"]["ok"]
    o = {x["key"]: x for x in FS.form_options([1, 1, 1], grouped=False)}
    assert o["bar"]["ok"] and o["strip"]["ok"] and not o["box"]["ok"] and "no groups" in o["box"]["why"]
    assert not {x["key"]: x for x in FS.form_options([5, 5], log_axis=True)}["bar"]["ok"]      # a log axis, not fold change
    assert {x["key"]: x for x in FS.form_options([5, 5], log_axis=True, is_fc=True)}["bar"]["ok"]
    s = {x["key"]: x for x in FC.survival_options(True, False)}
    assert s["km"]["ok"] and not s["forest"]["ok"] and "Cox" in s["forest"]["why"]
    assert s["survival_hist"]["why"] == FC.NO_SURVIVAL_HIST
    f = {x["key"]: x for x in FC.flow_options(0, 3)}
    assert f["flow_hist"]["ok"] and not f["flow_contour"]["ok"]
    f = {x["key"]: x for x in FC.flow_options(1, 0, one_gate=True)}
    assert not f["flow_hist"]["ok"] and "one" in f["flow_hist"]["why"]
    dz = {x["key"]: x for x in FC.dose_options(True, 0)}
    assert dz["curve"]["ok"] and not dz["ic50"]["ok"] and not dz["dose_bars"]["ok"]
    assert all(not o_["ok"] for o_ in FC.scrna_options(False, False, False))
    # resolve: a type the data cannot support is drawn as the default, with a figure-check row saying why
    opts = FC.survival_options(True, False)
    drawn, asked, row = FC.resolve({"show_as": {"p": "forest"}}, "p", "survival", opts, "km")
    assert drawn == "km" and asked == "forest" and "Cox" in row["text"]
    drawn, asked, row = FC.resolve({"show_as": {"*": "box"}}, "p", "survival", opts, "km")
    assert (drawn, asked, row) == ("km", "auto", None)              # "*" is for group panels only


def test_chart_types_are_figure_edits_with_versions_and_undo(demo):
    d, meta = demo["survival"]
    panels = {p["id"]: p for p in meta["panels"]}
    clean, _ = E.validate({"show_as": {"survival_km_survival": "cuminc", "tumour_growth": "spaghetti"}}, panels)
    E.save(d, clean, "Chart type: cumulative incidence")
    m = F.build(d)
    assert _panel(m, "survival_km_survival")["meta"]["chart"] == "cuminc"
    assert _panel(m, "tumour_growth")["meta"]["chart"] == "spaghetti" and "each animal's curve" in _panel(m, "tumour_growth")["legend"]
    E.undo(d)
    m = F.build(d)
    assert _panel(m, "survival_km_survival")["meta"]["chart"] == "km"
    with pytest.raises(E.Refused, match="show data as"):
        E.validate({"show_as": {"*": "km"}})                         # every group panel: group chart types only
    with pytest.raises(E.Refused, match="not one"):
        E.validate({"show_as": {"survival_km_survival": "pie"}})


def test_layouts_are_unchanged_by_a_chart_type(demo):
    d, meta = demo["flow"]
    gal0 = FL.gallery(meta)
    ed = FL.apply(meta, "flow_b", {"show_as": {"flow_pct_t_of_live": "strip"}}, "cell")
    ed0 = FL.apply(meta, "flow_b", {}, "cell")
    assert ed["layout"] == ed0["layout"] and ed["hidden"] == ed0["hidden"]
    assert ed["show_as"]["flow_pct_t_of_live"] == "strip"
    m = F.build(d, edits={"show_as": {"flow_pct_t_of_live": "strip"}})
    assert FL.gallery(m) == gal0


# ------------------------------------------------------------------ palettes: checked, labelled, harmonious
def test_validator_port_agrees_with_the_dataviz_script():
    # numbers read off validate_palette.js (light mode, surface #FFFFFF)
    oi = PL.check(FS.PALETTES["colorblind"]["colors"])
    assert oi["cvd"]["worst"]["de"] == 15.8 and oi["cvd"]["worst"]["vision"] == "deuteranopia"
    assert oi["normal"]["worst"]["de"] == 16.4 and [c for c, _ in oi["band"]["off"]] == ["#000000", "#F0E442"]
    tb = PL.check(["#4477AA", "#EE6677", "#228833", "#CCBB44", "#66CCEE", "#AA3377"])
    assert tb["cvd"]["worst"]["de"] == 8.9 and tb["cvd"]["worst"]["vision"] == "protanopia"
    assert [c for c, _ in tb["chroma"]["grey"]] == ["#4477AA"] and tb["normal"]["worst"]["de"] == 21.4
    assert PL.check(["#077E97", "#0000FF"])["chroma"]["ok"] is False      # the old "Greens, teal edges"


def test_every_categorical_palette_passes_the_validator_or_carries_its_label():
    words = {"cvd": [PL.LABEL_WORDS["cvd"]], "normal": [PL.LABEL_WORDS["normal"]],
             "chroma": [PL.LABEL_WORDS["grey"], PL.LABEL_WORDS["low_chroma"], PL.LABEL_WORDS["black"]],
             "band": [PL.LABEL_WORDS["black"], PL.LABEL_WORDS["dark"], PL.LABEL_WORDS["light"]]}
    info = {p["key"]: p for p in FS.palette_info()}
    for k in FS.CATEGORICAL:
        r = PL.check(FS.PALETTES[k]["colors"])
        for failed in PL.failed_checks(r):
            assert any(w in info[k]["labels"] for w in words[failed]), (k, failed, info[k]["labels"])
        anyp = PL.check(FS.PALETTES[k]["colors"], pairs="all")
        if anyp["cvd"]["state"] == "fail":
            assert PL.LABEL_WORDS["cvd"] in info[k]["labels"] and info[k]["cvd_safe"] is False, k
        assert info[k]["check_text"]
    assert info["npg"]["cvd_safe"] is False and "not colour-blind safe" in info["npg"]["labels"]
    assert info["colorblind"]["cvd_safe"] and not info["colorblind"].get("default")
    assert info["journal"]["cvd_safe"] and info["journal"]["default"]             # the default: grey control first
    assert PL.oklch(FS.PALETTES["journal"]["colors"][0])[1] < 0.01


def test_built_palettes_are_harmonious_and_pass_every_hard_check():
    built = [k for k in FS.CATEGORICAL if FS.PALETTES[k].get("built")]
    assert len(built) >= 4 and {"few"} == {FS.PALETTES[k]["group"] for k in built}
    for k in built:
        cols = FS.PALETTES[k]["colors"]
        r = PL.check(cols)
        assert PL.failed_checks(r) == [], (k, PL.failed_checks(r))
        assert r["cvd"]["state"] == "pass" and r["normal"]["ok"], k
        Ls = [PL.oklch(c)[0] for c in cols]
        Cs = [PL.oklch(c)[1] for c in cols]
        assert 0.43 <= min(Ls) and max(Ls) <= 0.77 and max(Cs) - min(Cs) < 0.08, (k, Ls, Cs)   # balanced chroma
        assert FS.PALETTES[k].get("harmony")
    steps = [PL.oklch(c)[0] for c in FS.PALETTES["blue_steps"]["colors"]]
    assert steps == sorted(steps, reverse=True)                    # shades of one hue: light to dark, in order
    assert "#0000FF" not in FS.PALETTES["ex_greens_violin"]["colors"]
    assert all("#BBBBBB" not in FS.PALETTES[k]["colors"] for k in ("tol_bright", "tol_vibrant"))
    assert FS.DIVERGING and all(FS.PALETTES[k]["kind"] == "diverging" for k in FS.DIVERGING)


def test_harmony_suggestions_and_a_picked_colour_reach_the_figure(tmp_path):
    groups = PL.harmony_suggestions("#0072B2", FS.PALETTES["colorblind"]["colors"])
    assert [g["group"] for g in groups] == ["Tints and shades", "Analogous and complementary", "From the palette"]
    shades = groups[0]["colors"]
    assert all(re.match(r"^#[0-9A-F]{6}$", c) for g in groups for c in g["colors"])
    Ls = [PL.oklch(c)[0] for c in shades]
    assert Ls == sorted(Ls) and abs(PL.oklch(groups[1]["colors"][1])[2] - (PL.oklch("#0072B2")[2] + 30) % 360) < 3
    sys.path.insert(0, str(Path(__file__).parent))
    from test_figure_system import _run
    d = _run(tmp_path)
    m = F.build(d)
    clean, _ = E.validate({"colors": {"KO": "#2a9d8f"}}, {p["id"]: p for p in m["panels"]}, series=["WT", "KO"])
    assert clean["colors"]["KO"] == "#2A9D8F"
    E.save(d, clean, "Colour of KO")
    m = F.build(d)
    svg = (d / _panel(m, "flow_pct_cd4_of_live")["files"]["svg"]).read_text().lower()
    assert "#2a9d8f" in svg


def test_figure_system_and_settings_carry_the_charts_and_the_strips(tmp_path):
    from benchanalyst import settings as sett
    from benchanalyst import web_figures as WF
    sysd = WF.system()
    assert set(sysd["charts"]["kinds"]) == set(FC.KINDS) and sysd["charts"]["charts"]["cuminc"]["kind"] == "survival"
    assert [g["key"] for g in sysd["palette_groups"]] == ["few", "categorical", "journal", "themes", "examples",
                                                          "sequential", "diverging"]
    assert len(sysd["forms"]) == 5                                  # the lab's "Show data as" setting keeps its forms
    row = next(s for s in sett.effective({}) if s["key"] == "figures.palette")
    assert {p["key"] for p in row["palettes"]} == set(FS.CATEGORICAL) and all(p["colors"] for p in row["palettes"])
    assert [g["key"] for g in row["palette_groups"]] == ["few", "categorical", "journal", "themes", "examples"]


# ------------------------------------------------------------------ copying a figure and its data (the clipboard)
from test_phase2 import finished  # noqa: E402,F401 - the finished-analysis fixture


def test_copy_endpoint_serves_the_page_and_panels_at_300_dpi(finished):  # noqa: F811
    import io

    from PIL import Image
    c, jid = finished.c, finished.jid
    st = c.get(f"/api/runs/{jid}/figure-editor").json()
    r = c.post(f"/api/runs/{jid}/figure-copy", json={}).json()          # the whole page, at its journal width
    assert r["panel"] is None and r["dpi"] == 300 and r["urls"]["png"].endswith("figure.png")
    img = Image.open(io.BytesIO(c.get(r["urls"]["png"]).content))
    assert abs(img.size[0] - r["width_mm"] / 25.4 * 300) <= 3 and round(img.info["dpi"][0]) == 300
    svg = c.get(r["urls"]["svg"]).text
    assert svg.lstrip().startswith(("<?xml", "<svg")) and "<text" in svg                        # vectors, text kept
    cell = next(x for x in st["page"]["cells"] if x["kind"] == "results")
    r = c.post(f"/api/runs/{jid}/figure-copy", json={"panel": cell["id"]}).json()  # one panel, as it stands on the page
    img = Image.open(io.BytesIO(c.get(r["urls"]["png"]).content))
    assert r["panel"] == cell["id"] and abs(img.size[0] / 300 * 25.4 - cell["w_mm"]) < 1.5 and r["dpi"] == 300
    assert c.get(r["urls"]["svg"]).status_code == 200
    tsv = c.get(r["data_url"])
    assert tsv.status_code == 200 and tsv.headers["content-type"].startswith("text/tab-separated-values")
    lines = tsv.text.rstrip("\n").split("\n")
    assert lines[0].split("\t")[0] == "sample" and len(lines) - 1 == int(tsv.headers["X-Rows"]) >= 2
    stored = {k: v for k, v in _stored(Path(finished.home) / "runs" / jid).items() if k.startswith("flow/metric/")}
    for row in lines[1:]:
        sample, _group, value, _note = row.split("\t")
        assert any(abs(float(value) - v) < 1e-9 for k, v in stored.items() if k.endswith(f"/{sample}")), row
    assert c.post(f"/api/runs/{jid}/figure-copy", json={"panel": "no_such_panel"}).status_code == 400


def test_copy_data_reads_the_table_the_drawn_chart_type_uses(demo):
    from benchanalyst import figcopy
    d, meta = demo["survival"]
    cols, rows, what = figcopy.panel_table(d, "survival_km_survival", meta)
    assert {"time", "surv"} <= set(cols) and rows and "curve" in what
    m = F.build(d, edits={"show_as": {"survival_km_survival": "forest"}})
    cols, rows, what = figcopy.panel_table(d, "survival_km_survival", m)
    assert "hr" in cols and "Cox" in what
    cols, rows, _ = figcopy.panel_table(d, "tumour_waterfall", meta)
    assert "best_pct" in cols
    F.build(d)
    d, meta = demo["plate"]
    pid = next(p["id"] for p in meta["panels"] if p["id"].startswith("plate_dr_"))
    cols, rows, _ = figcopy.panel_table(d, pid, meta)
    assert cols[0] == "compound" and "conc" in cols and rows
    d, meta = demo["scrna"]
    cols, rows, _ = figcopy.panel_table(d, "scrna_composition", meta)
    assert {"sample", "cell_type", "pct_of_cells"} <= set(cols)
    d, meta = demo["qpcr"]
    cols, rows, _ = figcopy.panel_table(d, "qpcr_genes", meta)
    assert cols == ["sample", "target", "fold_change"] and {r[1] for r in rows} >= {"IL6"}
    text = figcopy.tsv(cols, rows)
    assert text.count("\n") == len(rows) + 1 and "\t" in text.split("\n")[0]
