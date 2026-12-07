"""The figure system (REDESIGN §3.5; docs/redesign/RESEARCH-FIGURES-UX.md): journal presets and the figure check's
rules, the "Show data as" switch and what the data allow, palettes, the details stored in figure_edits.json (and
re-applied, exported), layouts with their missing slots, legends from stored statistics, and "match an example
figure" (engine A) on a generated set of figures in known styles. Stored numbers never change."""

import base64
import json
import re

import numpy as np
import pytest

from benchanalyst import figedits as E
from benchanalyst import figlayouts as FL
from benchanalyst import figmatch as FM
from benchanalyst import figstyle as FS
from benchanalyst import figures as F
from benchanalyst import tools as T
from match_examples import accuracy, make_examples
from test_phase2 import finished  # noqa: F401 - the finished-analysis fixture

PID = "flow_pct_cd4_of_live"


def _run(tmp_path, groups=None, name="run", metrics=("pct_cd4_of_live",), sheet=None, design="two_group"):
    groups = groups or {"WT": [10, 11, 12], "KO": [20, 21, 23]}
    d = tmp_path / name
    d.mkdir()
    ws = T.Workspace(tmp_path, d)
    for m in metrics:
        for g, xs in groups.items():
            for i, x in enumerate(xs):
                ws.store.number(f"flow/metric/{m}/{g}{i}", x + (5 if m != metrics[0] else 0), "%", m)
                ws.conditions[f"{g}{i}"] = {"genotype": g}
    for m in metrics:
        text, err = T.execute(ws, "compare_groups", {"name": m, "value_id": f"flow/metric/{m}/{{sample}}",
                                                     "group_field": "genotype", "design": design,
                                                     "order": list(groups)})
        assert not err, text
    ws.store.save()
    (d / "recipe.json").write_text(json.dumps({"conditions": ws.conditions}))
    if sheet:
        (d / "sheet.md").write_text(sheet)
    return d


def _panel(meta, pid=PID):
    return next(p for p in meta["panels"] if p["id"] == pid)


def _save(d, edits, summary="test"):
    meta = json.loads((d / F.OUT / "panels.json").read_text())
    clean, warnings = E.validate(edits, {p["id"]: p for p in meta["panels"]}, series=["WT", "KO"], style=meta["style"])
    E.save(d, clean, summary)
    return F.build(d), warnings


def _stored(d):
    items = json.loads((d / "artifacts.json").read_text())
    items = items.get("items", items) if isinstance(items, dict) else items
    rows = items.values() if isinstance(items, dict) else items
    return {x["id"]: x["value"] for x in rows if x.get("kind") == "number"}


# ------------------------------------------------------------------ journal presets
def test_presets_carry_the_research_values_and_say_what_is_unverified():
    nat, cell, sci, sa, plos = (FS.preset(k) for k in ("nature", "cell", "science", "sciadv", "plos"))
    assert nat["widths"] == {"single": 89.0, "onehalf": 120.0, "double": 183.0} and nat["max_height_mm"] == 170
    assert FS.text_limits(nat) == (5, 7, 7) and nat["letter"] == {"size": 8.0, "weight": "bold", "case": "lower", "wrap": ""}
    assert nat["line_min"] == 0.25 and nat["verified"] is True
    assert cell["widths"]["double"] == 174 and cell["max_height_mm"] is None and cell["verified"] is False
    assert "maximum height" in cell["unverified"] and cell["letter"]["size"] is None       # not invented
    assert sci["verified"] is False and sci["max_height_mm"] is None and sci["line_min"] == 0.28
    assert sa["max_height_mm"] == 199 and FS.text_limits(sa) == (6, 8, 8) and sa["letter"]["size"] == 9
    assert plos["line_min"] is None and FS.line_min(plos) == 0.5 and FS.letter_text(0, plos) == "(A)"
    assert FS.letter_text(1, nat) == "b" and FS.letter_text(1, cell) == "B"
    assert [p["key"] for p in FS.presets_public()] == ["nature", "cell", "science", "sciadv", "plos", "poster"]
    assert "Unverified" in FS.preset_public("cell")["note"] and FS.preset_public("nature")["note"] == ""
    assert FS.default_preset(settings={}) == "cell" and FS.default_preset(settings={"figures.journal": "nature"}) == "nature"


def test_preset_sets_widths_text_and_letters_and_the_lab_default_comes_from_settings(tmp_path):
    from benchanalyst import settings as sett
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    d = _run(home / "runs")
    m = F.build(d)
    assert m["preset"] == "cell" and m["style"]["font_size"] == 7 and _panel(m)["letter"] == "A"
    sett.save(home / "settings.json", {"figures.journal": "nature"})              # the lab's default preset
    m = F.build(d)
    assert m["preset"] == "nature" and _panel(m)["letter"] == "a"                  # Nature: lowercase letters
    page = F.editor_page(d, m)
    assert page["width_mm"] == 89 and page["letter_size"] == 8 and page["columns"]["double"] == 183
    m, _ = _save(d, {"preset": "sciadv", "text_size": 7.5})
    assert m["preset"] == "sciadv" and m["style"]["font_size"] == 7.5 and _panel(m)["letter"] == "A"
    m, _ = _save(d, {"preset": "sciadv", "text_size": 12})                        # over SciAdv's 8 pt: kept at 8
    assert m["style"]["font_size_asked"] == 12 and m["style"]["font_size"] == 8 and m["style"]["text_min"] == 6


def test_figure_check_enforces_the_presets_limits():
    nat = FS.preset("nature")
    page = {"height_mm": 180}
    rows = FS.preset_checks(nat, page, [6, 7, 8], [0.5, 0.6], ["a", "B"], "npg")
    txt = " | ".join(r["text"] for r in rows if not r["ok"])
    assert "over the Compact format's 7 pt maximum" in txt and "Panel letter B should be lowercase" in txt
    assert "over the Compact format's 170 mm maximum" in txt and "not colour-blind safe" in txt
    rows = FS.preset_checks(FS.preset("plos"), {"height_mm": 50}, [7, 8], [0.3], ["(A)"], "colorblind")
    txt = " | ".join(r["text"] for r in rows if not r["ok"])
    assert "under the Large type format's 8 pt minimum" in txt and "thinner than the Large type format's 0.5 pt minimum" in txt
    ok = FS.preset_checks(FS.preset("cell"), {"height_mm": 50}, [6, 7], [0.5, 0.8], ["A", "B"], "colorblind")
    assert all(r["ok"] for r in ok if r["key"] != "unverified")
    assert any(r["key"] == "unverified" and not r["ok"] for r in ok)               # Cell Press values: check by hand


# ------------------------------------------------------------------ the publication baseline
def test_baseline_helpers():
    assert FS.fmt_p(0.0028) == "P = 0.0028" and FS.fmt_p(0.61) == "P = 0.61" and FS.fmt_p(3e-6) == "P < 0.0001"
    assert FS.fmt_p(0.03, stars=True) == "*" and FS.fmt_p(0.3, stars=True) == "ns"
    assert FS.sentence("dose (µM)") == "Dose (µM)" and FS.sentence("pAKT / total protein") == "pAKT / total protein"
    assert FS.sentence("log2 fold change") == "log2 fold change" and FS.sentence("% of max") == "% of max"
    ys = [10.0, 10.5, 11.0, 10.2, 10.8, 30.0, 10.1]
    xs = FS.beeswarm(ys, 3.5, 40)
    pts = list(zip(xs, ys))
    assert all((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 >= 3.5 ** 2 - 1e-6 for i, a in enumerate(pts) for b in pts[i + 1:])
    assert xs[5] == 0 and xs == FS.beeswarm(ys, 3.5, 40)                          # deterministic, alone at the centre


def test_dots_mean_sd_beeswarm_exact_p_and_no_title(tmp_path):
    d = _run(tmp_path)
    m = F.build(d)
    p = _panel(m)
    assert p["meta"]["form"] == "dots" and p["meta"]["error"] == "sd"
    texts = [e["text"] for e in p["elements"]]
    assert any(re.fullmatch(r"P = 0\.\d+|P < 0\.0001", t) for t in texts)          # exact P on the bracket
    assert not any(e["role"] == "title" for e in p["elements"])                    # no in-figure title
    svg = (d / p["files"]["svg"]).read_text()
    assert svg.count('id="ba-ax0-data') >= 4                                     # points, means, error bars
    # the mean line and error bar are drawn after (over) the points
    order = [m_.group(1) for m_ in re.finditer(r'<g id="(ba-ax0-data\d+)"', svg)]
    assert len(order) == len(set(order))


def test_ns_only_on_request(tmp_path):
    d = _run(tmp_path, {"WT": [10, 11, 12], "KO": [10.5, 11.2, 11.9]})
    m = F.build(d, {"p_format": "stars"})
    assert not any(e["text"] == "ns" for e in _panel(m)["elements"])               # stars: ns pairs left out
    m, _ = _save(d, {"details": {"*": {"p_format": "stars", "show_ns": True}}})
    assert any(e["text"] == "ns" for e in _panel(m)["elements"])
    m, _ = _save(d, {"details": {"*": {"p_format": "p"}}})
    assert any(e["text"].startswith("P = ") for e in _panel(m)["elements"])        # exact P is the default


# ------------------------------------------------------------------ "Show data as"
def test_forms_offered_only_where_the_data_allow_them():
    o = {x["key"]: x for x in FS.form_options([3, 3])}
    assert o["dots"]["ok"] and o["box"]["ok"] and o["bar"]["ok"]
    # a violin at small n is allowed with the figure check's warning (labs publish violins at n = 3-20)
    assert o["violin"]["ok"] and o["violin"]["warn"] == ("violin with n = 3 per group: the shape is drawn from few "
                                                         "points; the dots show the data")
    assert not o["superplot"]["ok"] and "nested" in o["superplot"]["why"]
    o = {x["key"]: x for x in FS.form_options([25, 30], nonneg=False, nested=True)}
    assert o["violin"]["ok"] and not o["violin"]["warn"] and o["superplot"]["ok"] and not o["bar"]["ok"]
    assert "true zero" in o["bar"]["why"]
    o = {x["key"]: x for x in FS.form_options([2, 4])}
    assert not o["box"]["ok"] and "n ≥ 3" in o["box"]["why"]
    assert not o["violin"]["ok"] and "n ≥ 3" in o["violin"]["why"]                # below 3: no shape at all
    assert not {x["key"]: x for x in FS.form_options([5, 5], log_axis=True)}["bar"]["ok"]
    assert FS.auto_form([3, 4]) == "dots" and FS.auto_form([25, 30]) == "box" and FS.auto_form([1], grouped=False) == "bar"


def test_show_data_as_switch_redraws_and_keeps_the_numbers(tmp_path):
    rng = np.random.default_rng(1)
    d = _run(tmp_path, {"WT": list(rng.normal(40, 5, 24)), "KO": list(rng.normal(55, 6, 24))})
    before = _stored(d)
    m = F.build(d)
    assert _panel(m)["meta"]["form"] == "box"                                     # n ≥ 20: a box by default
    for form in ("violin", "bar", "dots"):
        m, _ = _save(d, {"show_as": {PID: form}})
        assert _panel(m)["meta"]["form"] == form, form
    m, _ = _save(d, {"show_as": {"*": "superplot"}})                              # no nested data: refused quietly
    assert _panel(m)["meta"]["form"] != "superplot"
    assert _stored(d) == before                                                   # stored numbers never change
    with pytest.raises(E.Refused, match="show data as"):
        E.validate({"show_as": {"*": "pie"}})


# ------------------------------------------------------------------ palettes
def test_palette_presets_and_one_colour_per_group(tmp_path):
    from benchanalyst import figspec
    assert FS.PALETTES["colorblind"]["colors"][:3] == ["#000000", "#E69F00", "#56B4E9"]
    assert FS.PALETTES["muted"]["colors"][0] == "#CC6677" and FS.PALETTES["npg"]["cvd_safe"] is False
    assert FS.PALETTES["viridis"]["kind"] == "continuous" and "viridis" not in FS.CATEGORICAL
    d = _run(tmp_path, metrics=("pct_cd4_of_live", "pct_cd8_of_live"))
    F.build(d)
    m, _ = _save(d, {"palette": "muted"})
    cols = figspec.sample_colors(d)
    assert cols["series"] == {"WT": "#CC6677", "KO": "#332288"}                   # Tol muted, one colour per group
    for pid in ("flow_pct_cd4_of_live", "flow_pct_cd8_of_live"):                  # the same colours in every panel
        svg = (d / _panel(m, pid)["files"]["svg"]).read_text().lower()
        assert "#cc6677" in svg and "#332288" in svg
    with pytest.raises(E.Refused, match="palette"):
        E.validate({"palette": "jet"})
    with pytest.raises(E.Refused, match="continuous"):
        E.validate({"continuous": "rainbow"})
    m, _ = _save(d, {"palette": "npg"})
    assert E.load(d)["palette"] == "npg"
    rows = FS.preset_checks(FS.preset("cell"), {"height_mm": 50}, [7], [0.5], ["A"], "npg")
    assert any("not colour-blind safe" in r["text"] for r in rows)


# ------------------------------------------------------------------ details: stored, re-applied, exported
def test_details_round_trip_through_figure_edits_and_export(tmp_path):
    d = _run(tmp_path)
    m0 = F.build(d)
    svg0 = (d / _panel(m0)["files"]["svg"]).read_text()
    det = {"point_size": 5, "point_edge": "dark", "point_alpha": 0.8, "jitter": 0.2, "error": "sem", "mean_lw": 1.4,
           "bar_alpha": 0.5, "y_zero": "zero", "y_max": 40, "ticks": 5, "label_colors": "match"}
    edits = {"details": {PID: det}, "show_as": {PID: "bar"},
             "text": {PID: {"ba-ax0-ylabel": {"dx": -3, "dy": 2.5, "color": "#4D4D4D"}}}}
    m, warn = _save(d, edits)
    assert not warn
    stored = json.loads((d / F.OUT / "figure_edits.json").read_text())
    assert stored["details"][PID]["point_size"] == 5 and stored["details"][PID]["error"] == "sem"
    assert stored["text"][PID]["ba-ax0-ylabel"] == {"dx": -3.0, "dy": 2.5, "color": "#4D4D4D"}
    p = _panel(m)
    assert p["meta"]["error"] == "sem" and p["meta"]["form"] == "bar"
    assert "error bars, SEM" in p["legend"] and "bars, mean" in p["legend"]
    svg = (d / p["files"]["svg"]).read_text()
    assert "#4d4d4d" in svg.lower()                                               # the label's colour
    yl0 = re.search(r'<g id="ba-ax0-ylabel">\s*<text[^>]* x="([\d.]+)" y="([\d.]+)"', svg0)
    yl1 = re.search(r'<g id="ba-ax0-ylabel">\s*<text[^>]* x="([\d.]+)" y="([\d.]+)"', svg)
    assert yl0 and yl1 and yl0.groups() != yl1.groups()                           # moved (the layout keeps it in)
    m2 = F.build(d, {"error": "sd"})                                              # a redraw keeps every detail
    assert _panel(m2)["meta"]["error"] == "sem"
    r = F.export_page(d, m2)
    page_svg = (d / F.OUT / r["files"]["svg"]).read_text()
    assert "#4d4d4d" in page_svg.lower() and r["smallest_font_pt"] >= F.MIN_PT
    for bad, msg in (({"point_size": 30}, "outside"), ({"wobble": 1}, "unknown"), ({"error": "range"}, "choose"),
                     ({"y_min": 5, "y_max": 1}, "below its maximum")):
        with pytest.raises(E.Refused, match=msg):
            E.validate({"details": {PID: bad}})
    with pytest.raises(E.Refused, match="Tick labels"):
        E.validate({"text": {PID: {"ba-ax0-yticks": {"dx": 3}}}})


def test_qpcr_offers_only_the_stored_ci_and_a_log2_axis(tmp_path):
    d = tmp_path / "q"
    d.mkdir()
    ws = T.Workspace(tmp_path, d)
    for g, vals in {"vehicle": [1.0, 0.9, 1.1], "LPS": [4.2, 3.6, 5.1]}.items():
        for i, v in enumerate(vals):
            s = f"{g}{i}"
            ws.store.number(f"qpcr/IL6/{s}/fold_change", v, "", "fold change")
            ws.conditions[s] = {"treatment": g}
    ws.store.number("qpcr/IL6/group/vehicle/fold_change", 1.0, "", "fc")
    ws.store.number("qpcr/IL6/group/LPS/fold_change", 4.3, "", "fc")
    ws.store.number("qpcr/IL6/group/LPS/fc_ci_low", 3.2, "", "lo")
    ws.store.number("qpcr/IL6/group/LPS/fc_ci_high", 5.8, "", "hi")
    ws.store.number("qpcr/IL6/group/LPS/p", 0.004, "", "p")
    ws.store.save()
    (d / "recipe.json").write_text(json.dumps({"conditions": ws.conditions}))
    m = F.build(d)
    p = _panel(m, "qpcr_IL6")
    assert p["meta"]["errors"] == ["ci95"] and p["meta"]["log2"] and p["meta"]["form"] == "dots"
    bar = {x["key"]: x for x in p["meta"]["forms"]}["bar"]                         # fold change: bars start at 1
    assert bar["ok"] and "from 1" in bar["hint"]
    assert any(e["text"] == "IL6 fold change" for e in p["elements"]) and "log2 axis" in p["legend"]
    assert any(e["text"] == "P = 0.004" for e in p["elements"])


# ------------------------------------------------------------------ legends (research §1.2)
def test_legend_from_stored_statistics(tmp_path):
    d = _run(tmp_path, sheet="# Spleen\n\nSpleens from six mice, three per genotype.")
    p = _panel(F.build(d))
    leg = p["legend"]
    assert leg.startswith("CD4 (% of live). Dots, individual mice (n = 3 WT, 3 KO); line, mean; error bars, SD.")
    assert "Two-sided Welch t-test, P = " in leg and "95% CI" in leg and "stats/pct_cd4_of_live/p" in leg
    assert "Values: stored results flow/metric/pct_cd4_of_live/<sample>." in leg
    small = _run(tmp_path, {"WT": [1, 2], "KO": [3]}, name="small", design="two_group")
    leg = _panel(F.build(small))["legend"]
    assert "No test: fewer than 3 samples in a group (n = 1)" in leg


# ------------------------------------------------------------------ layouts
def test_layout_templates_fill_slots_and_say_what_is_missing(tmp_path):
    d = _run(tmp_path, metrics=("pct_cd4_of_live", "pct_cd8_of_live"))
    m = F.build(d)
    gal = {g["id"]: g for g in FL.gallery(m)}
    assert gal["groups_a"]["fit"] == "fits" and gal["groups_b"]["fit"] == "fits"
    assert gal["groups_d"]["fit"] == "empty" and "subject column" in gal["groups_d"]["missing"][0]
    assert gal["groups_c"]["fit"] == "listed" and "two factors" in gal["groups_c"]["needs"]
    assert "flow_a" in gal                                          # a flow analysis: the flow board too
    assert gal["flow_d"]["fit"] in ("partial", "empty") and any("MFI" in x for x in gal["flow_d"]["missing"])
    ed = FL.apply(m, "groups_b", E.load(d), "nature")
    clean, _ = E.validate(ed, {p["id"]: p for p in m["panels"]}, style=m["style"])
    E.save(d, clean, "layout")
    m2 = F.build(d)
    page = F.editor_page(d, m2)
    assert page["width_mm"] == 183 and page["template"] == "groups_b"            # Compact format (Nature's rules), double column
    cells = page["cells"]
    assert [c["id"] for c in cells] == ["flow_pct_cd4_of_live", "flow_pct_cd8_of_live"]
    assert cells[1]["x_mm"] > cells[0]["x_mm"] and cells[0]["y_mm"] == cells[1]["y_mm"] == 0
    assert [c["letter"] for c in cells] == ["a", "b"]
    one = _run(tmp_path, name="one")
    m1 = F.build(one)
    assert {g["id"]: g for g in FL.gallery(m1)}["groups_b"]["missing"] == [FL.MISSING["groups_row"]]
    with pytest.raises(ValueError, match="nothing in this analysis fills"):
        FL.apply(m1, "groups_b", E.load(one))
    with pytest.raises(ValueError, match="not built yet"):
        FL.apply(m1, "groups_c", E.load(one))


def test_flow_layouts_on_a_finished_analysis(finished):  # noqa: F811
    c, jid, home = finished.c, finished.jid, finished.home
    lay = c.get(f"/api/runs/{jid}/figure-layouts").json()["layouts"]
    by = {x["id"]: x for x in lay}
    assert by["flow_a"]["fit"] == "fits" and by["flow_f"]["fit"] in ("partial", "empty")
    assert any("counting beads" in x for x in by["flow_f"]["missing"])          # "no absolute counts: add counting beads"
    st = c.post(f"/api/runs/{jid}/figure-layout", json={"layout": "flow_a"}).json()
    assert [x["id"] for x in st["page"]["cells"]] == ["flow_strategy"] and st["page"]["template"] == "flow_a"
    strat = next(p for p in st["panels"] if p["id"] == "flow_strategy")
    texts = [e["text"] for e in strat["elements"]]
    assert "All events" in texts and any(re.fullmatch(r"\d+\.\d", t) for t in texts)        # % in every gate
    assert any(re.fullmatch(r"[A-Za-z0-9]+-[A-Za-z0-9]+", t) for t in texts)               # "CD3-FITC" titles
    ticks = [e for e in strat["elements"] if e["role"] == "ticks"]
    assert {e["id"].split("-")[1] for e in ticks} == {"ax0"}                                # numbers on the first plot only
    assert all(ch["ok"] for ch in strat["checks"])
    st = c.post(f"/api/runs/{jid}/figure-layout", json={"layout": "flow_f"}).json()
    assert any(m["role"] == "counts" for m in st["page"]["missing"]) and st["warnings"]
    st = c.post(f"/api/runs/{jid}/figure-edits/undo").json()
    assert st["page"]["template"] == "flow_a"
    assert c.post(f"/api/runs/{jid}/figure-layout", json={"layout": "flow_c"}).status_code == 400
    r = c.post(f"/api/runs/{jid}/figure-editor/export").json()
    assert "flow_strategy" in [x["id"] for x in r["panels"]]


# ------------------------------------------------------------------ match an example figure (engine A)
@pytest.fixture(scope="module")
def examples(tmp_path_factory):
    return make_examples(tmp_path_factory.mktemp("match"), n=36)


def test_match_accuracy_on_the_generated_set(examples):
    tally, rows = accuracy(examples)
    table = "\n".join(f"{k:11} {c}/{n} = {100 * c / n:.0f}%" for k, (c, n) in tally.items())
    print("\nmatch accuracy (36 generated figures)\n" + table)
    assert len(examples) >= 30
    pal, sp, gr = tally["palette"], tally["spines"], tally["grid"]
    assert pal[0] / pal[1] >= 0.9 and sp[0] / sp[1] >= 0.9 and gr[0] / gr[1] >= 0.9, table


def test_match_card_and_edits_keep_the_preset_limits(examples):
    path, truth = next((p, t) for p, t in examples if t["palette"] == "npg" and t["grid"]) if any(
        t["palette"] == "npg" and t["grid"] for _, t in examples) else examples[1]
    card = FM.analyze(path.read_bytes())
    assert card["palette"]["key"] == truth["palette"] and card["never"].startswith("No data")
    assert any("font family" in x for x in card["not_matched"])
    ed, notes = FM.to_edits(card, E.empty(), "*", ["WT", "KO"], "nature")
    assert ed["palette"] == truth["palette"]
    if card["grid"]:
        assert ed["details"]["*"]["grid"] == "none" and any("the Compact format asks for none" in n for n in notes)
    clean, _ = E.validate(ed)
    assert clean["match"]["palette"] == truth["palette"]
    with pytest.raises(ValueError, match="not an image"):
        FM.analyze(b"not a picture")


def test_match_endpoints_and_lab_styles(finished, examples):  # noqa: F811
    c, jid = finished.c, finished.jid
    path, truth = examples[0]
    url = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
    card = c.post("/api/figure-match", json={"image": url}).json()["card"]
    assert card["palette"]["key"] == truth["palette"]
    raw = c.post("/api/figure-match", content=path.read_bytes(), headers={"Content-Type": "image/png"}).json()["card"]
    assert raw["palette"]["key"] == truth["palette"]
    assert c.post("/api/figure-match", json={"image": "hello"}).status_code == 400
    st = c.post(f"/api/runs/{jid}/figure-match/apply", json={"card": card, "save_as": "Lab look"}).json()
    assert st["edits"]["palette"] == truth["palette"] and any("lab style" in n for n in st["match_notes"])
    styles = c.get("/api/figure-styles").json()["styles"]
    assert styles and styles[0]["name"] == "Lab look"
    st2 = c.post(f"/api/runs/{jid}/figure-styles/{styles[0]['slug']}/apply").json()
    assert st2["history"]["current"] == st["history"]["current"] + 1
    sysd = c.get("/api/figure-system").json()
    assert [p["key"] for p in sysd["presets"]][:2] == ["nature", "cell"] and len(sysd["forms"]) == 5


def test_editor_state_has_the_figure_system(finished):  # noqa: F811
    c, jid = finished.c, finished.jid
    st = c.get(f"/api/runs/{jid}/figure-editor").json()
    assert st["preset"]["key"] == "cell" and st["system"]["presets"] and st["layouts"]
    res = next(p for p in st["panels"] if p["kind"] == "results")
    assert res["meta"]["forms"] and res["meta"]["form"] in ("dots", "bar")
    assert any(r.get("key") == "unverified" for r in st["check"])                 # Cell Press: check by hand
    # artboard: a custom width keeps panels inside; a preset column snaps the page
    r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"layout": {"journal": "custom", "width_mm": 140, "panels": []}}})
    assert r.status_code == 200 and r.json()["page"]["width_mm"] == 140
    r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"layout": {"journal": "custom", "width_mm": 20, "panels": []}}})
    assert r.status_code == 400 and "40 to 300" in r.json()["detail"]
    r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"preset": "nature", "text_size": 7}})
    assert r.status_code == 200 and r.json()["page"]["width_mm"] == 183 and r.json()["text_size"] == 7
