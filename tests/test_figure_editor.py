"""The Figures editor (REDESIGN §3.5, Phase 3): edits are a declarative layer over figures drawn only from stored
results. They are keyed by element ids figures.py gives every text and mark, survive a redraw, a style change and a
new version of the analysis, reach SVG, PDF and PNG, never touch data marks, and keep the 6 pt minimum and the
journal width. Each saved edit set is a version, with undo and redo."""

import json
import re
import shutil

import numpy as np
import pytest
from PIL import Image
from pypdf import PdfReader

from benchanalyst import figedits as E
from benchanalyst import figures as F
from benchanalyst import tools as T
from test_phase2 import _wait_edit, finished  # noqa: F401 - the finished-analysis fixture

PID = "flow_pct_cd4_of_live"


def _run(tmp_path, groups=None, name="run"):
    """A finished-looking run: one flow metric per sample by group, with the stored two-group test."""
    groups = groups or {"WT": [10, 11, 12], "KO": [20, 21, 23]}
    d = tmp_path / name
    d.mkdir()
    ws = T.Workspace(tmp_path, d)
    for g, xs in groups.items():
        for i, x in enumerate(xs):
            ws.store.number(f"flow/metric/pct_cd4_of_live/{g}{i}", x, "%", "pct_cd4_of_live")
            ws.conditions[f"{g}{i}"] = {"genotype": g}
    text, err = T.execute(ws, "compare_groups", {"name": "cd4", "value_id": "flow/metric/pct_cd4_of_live/{sample}",
                                                 "group_field": "genotype", "design": "two_group",
                                                 "order": list(groups)})
    assert not err, text
    ws.store.save()
    (d / "recipe.json").write_text(json.dumps({"conditions": ws.conditions}))
    return d


def _panel(meta, pid=PID):
    return next(p for p in meta["panels"] if p["id"] == pid)


def _save(d, edits, summary="test"):
    meta = json.loads((d / F.OUT / "panels.json").read_text())
    clean, warnings = E.validate(edits, {p["id"]: p for p in meta["panels"]}, series=["WT", "KO"], style=meta["style"])
    E.save(d, clean, summary)
    return F.build(d), warnings


def _data_paths(svg):
    """The drawing of every data mark in an SVG: its id and path data (or image size)."""
    out = {}
    for m in re.finditer(r'<g id="(ba-ax\d+-data\d+)">(.*?)</g>', svg, re.S):
        out[m.group(1)] = re.findall(r'\bd="([^"]+)"', m.group(2))
    return out


# ------------------------------------------------------------------ element ids
def test_every_text_and_mark_has_a_stable_id(tmp_path):
    d = _run(tmp_path)
    m = F.build(d)
    p = _panel(m)
    els = {e["id"]: e for e in p["elements"]}
    assert els["ba-ax0-ylabel"]["orig"] == "CD4 (% of live)" and els["ba-ax0-ylabel"]["edit_text"]
    assert els["ba-ax0-yticks"]["role"] == "ticks" and not els["ba-ax0-yticks"]["edit_text"]
    assert els["ba-ax0-yticks"]["edit_size"]
    assert any(e["role"] == "label" and "P = " in e["text"] for e in p["elements"])    # the bracket's exact P
    svg = (d / p["files"]["svg"]).read_text()
    assert 'id="ba-ax0-ylabel"' in svg and 'id="ba-ax0-xticks-0"' in svg and 'id="ba-ax0-data0"' in svg
    # the same ids on a redraw, and at another width
    m2 = F.build(d, {"width_mm": 120, "journal": "custom"}, draw_to=tmp_path / "w120")
    assert {e["id"] for e in _panel(m2)["elements"]} == set(els)


# ------------------------------------------------------------------ edits reach every file and survive a redraw
def test_edits_apply_to_svg_pdf_and_png(tmp_path):
    d = _run(tmp_path)
    m0 = F.build(d)
    png0 = np.asarray(Image.open(d / _panel(m0)["files"]["png"]).convert("RGB"))
    m, warnings = _save(d, {"text": {PID: {"ba-ax0-ylabel": {"text": "CD4+ T cells (% of live)", "size": 9},
                                           "ba-ax0-yticks": {"size": 7.5}}},
                            "annotations": {PID: [{"id": "n1", "text": "day 7", "x": 0.6, "y": 0.05, "size": 7}]},
                            "colors": {"KO": "#D55E00"}})
    assert not warnings
    p = _panel(m)
    svg = (d / p["files"]["svg"]).read_text()
    assert "CD4+ T cells (% of live)" in svg and "day 7" in svg and 'id="ba-ann-n1"' in svg
    assert "font-size: 9px" in svg and "#d55e00" in svg.lower()
    text = PdfReader(d / p["files"]["pdf"]).pages[0].extract_text()
    assert "CD4+ T cells" in text and "day 7" in text
    png = np.asarray(Image.open(d / p["files"]["png"]).convert("RGB"))
    vermilion = np.all(np.abs(png.astype(int) - [0xD5, 0x5E, 0x00]) < 6, axis=-1).sum()
    assert vermilion > 50 and png.shape != png0.shape or not np.array_equal(png, png0)
    # a redraw with another style keeps every edit
    m2 = F.build(d, {"error": "sem", "palette": "colorblind"})
    svg2 = (d / _panel(m2)["files"]["svg"]).read_text()
    assert "CD4+ T cells (% of live)" in svg2 and "day 7" in svg2 and "#d55e00" in svg2.lower()
    els = {e["id"]: e for e in _panel(m2)["elements"]}
    assert els["ba-ax0-ylabel"]["text"] == "CD4+ T cells (% of live)" and els["ba-ax0-ylabel"]["size"] == 9
    assert els["ba-ax0-yticks"]["size"] == 7.5 and els["ba-ann-n1"]["role"] == "annotation"


def test_colour_edit_reaches_results_cards_and_keeps_one_colour_per_group(tmp_path):
    from benchanalyst import figspec
    d = _run(tmp_path)
    F.build(d)
    _save(d, {"colors": {"KO": "#CC79A7"}})
    cols = figspec.sample_colors(d)
    assert cols["series"] == {"WT": "#8C8C8C", "KO": "#CC79A7"}       # the default palette: the control in grey first
    assert {cols["colors"][s] for s in ("KO0", "KO1", "KO2")} == {"#CC79A7"}


# ------------------------------------------------------------------ what may not change
def test_data_marks_and_data_labels_are_refused(tmp_path):
    d = _run(tmp_path)
    m = F.build(d)
    panels = {p["id"]: p for p in m["panels"]}
    for bad in ({"ba-ax0-data0": {"size": 8}}, {"ba-ax0-data2": {"text": "50"}}):
        with pytest.raises(E.Refused, match="stored results"):
            E.validate({"text": {PID: bad}}, panels)
    with pytest.raises(E.Refused, match="Tick labels"):
        E.validate({"text": {PID: {"ba-ax0-yticks": {"text": "0, 50, 100"}}}}, panels)
    label = next(e["id"] for e in _panel(m)["elements"] if e["role"] == "label")
    with pytest.raises(E.Refused, match="p-value"):
        E.validate({"text": {PID: {label: {"text": "p = 0.0001"}}}}, panels)
    with pytest.raises(E.Refused, match="not an element"):
        E.validate({"text": {PID: {"rect_3": {"size": 8}}}}, panels)
    # the unit an axis label carries comes from the stored results: it must stay
    with pytest.raises(E.Refused, match="% of live"):
        E.validate({"text": {PID: {"ba-ax0-ylabel": {"text": "CD4 (pg/mL)"}}}}, panels)
    E.validate({"text": {PID: {"ba-ax0-ylabel": {"text": "CD4⁺ cells (% of live)"}}}}, panels)


def test_six_point_minimum_is_enforced(tmp_path):
    d = _run(tmp_path)
    panels = {p["id"]: p for p in F.build(d)["panels"]}
    for edits in ({"text": {PID: {"ba-ax0-ylabel": {"size": 5}}}},
                  {"text": {PID: {"ba-ax0-xticks": {"size": 5.9}}}},
                  {"annotations": {PID: [{"id": "a", "text": "x", "x": 0.5, "y": 0.5, "size": 4}]}},
                  {"letters": {"size": 5.5}}):
        with pytest.raises(E.Refused, match="6 pt minimum"):
            E.validate(edits, panels)
    clean, _ = E.validate({"text": {PID: {"ba-ax0-ylabel": {"size": 6}}}}, panels)
    assert clean["text"][PID]["ba-ax0-ylabel"]["size"] == 6


def test_edits_never_change_the_plotted_numbers(tmp_path):
    d = _run(tmp_path)
    m0 = F.build(d)
    p0 = _panel(m0)
    paths0 = _data_paths((d / p0["files"]["svg"]).read_text())
    m, _ = _save(d, {"colors": {"WT": "#009E73"}})              # colour only: the layout does not move
    p1 = _panel(m)
    assert p1["data_sig"] == p0["data_sig"]
    assert _data_paths((d / p1["files"]["svg"]).read_text()) == paths0
    m, _ = _save(d, {"text": {PID: {"ba-ax0-ylabel": {"text": "A much longer label (% of live)", "size": 11}}},
                     "colors": {"WT": "#009E73"}})
    assert _panel(m)["data_sig"] == p0["data_sig"]               # text moves the axes, never the numbers


# ------------------------------------------------------------------ versions: undo and redo
def test_each_saved_edit_set_is_a_version_with_undo_and_redo(tmp_path):
    d = _run(tmp_path)
    F.build(d)
    _save(d, {"text": {PID: {"ba-ax0-ylabel": {"text": "first (% of live)"}}}}, "first")
    _save(d, {"text": {PID: {"ba-ax0-ylabel": {"text": "second (% of live)"}}}}, "second")
    h = E.history(d)
    assert h["current"] == 2 and h["can_undo"] and not h["can_redo"]
    assert [v["summary"] for v in h["versions"]] == ["first", "second"]
    assert E.undo(d) == 1 and E.load(d)["text"][PID]["ba-ax0-ylabel"]["text"] == "first (% of live)"
    assert E.undo(d) == 0 and E.is_empty(E.load(d))
    with pytest.raises(E.Refused):
        E.undo(d)
    assert E.redo(d) == 1 and E.redo(d) == 2
    assert "second (% of live)" in (d / _panel(F.build(d))["files"]["svg"]).read_text()
    E.undo(d)
    _save(d, {"text": {PID: {"ba-ax0-ylabel": {"text": "third (% of live)"}}}}, "third")    # a new branch
    assert not E.history(d)["can_redo"] and len(E.history(d)["versions"]) == 3                # nothing deleted


def test_a_new_version_of_the_analysis_starts_from_its_parents_edits(tmp_path):
    parent = _run(tmp_path, name="parent")
    F.build(parent)
    _save(parent, {"text": {PID: {"ba-ax0-ylabel": {"text": "CD4 T (% of live)"}}}, "colors": {"KO": "#D55E00"}})
    child = tmp_path / "child"
    shutil.copytree(parent, child, ignore=shutil.ignore_patterns(F.OUT))
    assert E.inherit(child, parent, "parent")
    assert E.load(child)["colors"] == {"KO": "#D55E00"} and E.history(child)["inherited_from"] == "parent"
    assert not E.inherit(child, parent)                                    # once: its own history wins after
    assert "CD4 T (% of live)" in (child / _panel(F.build(child))["files"]["svg"]).read_text()


# ------------------------------------------------------------------ the page: move, resize, reorder, export
def test_page_layout_is_checked_and_exports_at_the_exact_width(tmp_path):
    d = _run(tmp_path)
    m = F.build(d)
    m["panels"].append({**_panel(m), "id": "twin"})            # a second panel id to lay out (same drawing)
    shutil.copy(d / F.OUT / f"{PID}.svg", d / F.OUT / "twin.svg")
    panels = {p["id"]: p for p in m["panels"]}
    with pytest.raises(E.Refused, match="past the edge"):
        E.validate({"layout": {"journal": "double", "panels": [{"id": PID, "x_mm": 100, "y_mm": 0, "w_mm": 85}]}}, panels)
    with pytest.raises(E.Refused, match="narrower than 35 mm"):
        E.validate({"layout": {"journal": "double", "panels": [{"id": PID, "x_mm": 0, "y_mm": 0, "w_mm": 20}]}}, panels)
    with pytest.raises(E.Refused, match="page width"):
        E.validate({"layout": {"journal": "poster", "panels": []}}, panels)
    _save(d, {"layout": {"journal": "double", "panels": [{"id": PID, "x_mm": 30, "y_mm": 12, "w_mm": 120}]},
              "text": {PID: {"ba-ax0-ylabel": {"text": "Edited (% of live)"}}}, "letters": {"size": 9}})
    page = F.editor_page(d)
    c = page["cells"][0]
    assert (c["x_mm"], c["y_mm"], c["w_mm"]) == (30, 12, 120) and abs(c["drawn_mm"] - 120) < 0.05   # drawn at width
    r = F.export_page(d)
    out = d / F.OUT
    svg = (out / r["files"]["svg"]).read_text()
    assert re.search(r'<svg[^>]*width="493\.2pt"', svg) and "Edited (% of live)" in svg
    assert 'font-size="9"' in svg                                            # the letters at the edited size
    pdf = PdfReader(out / r["files"]["pdf"]).pages[0]
    assert abs(float(pdf.mediabox.width) - 174 / 25.4 * 72) < 0.2 and "Edited" in pdf.extract_text()
    png = Image.open(out / r["files"]["png"])
    assert abs(png.width - 174 / 25.4 * 300) <= 1
    assert r["smallest_font_pt"] >= F.MIN_PT


def test_reorder_renumbers_letters_and_hidden_panels_leave_the_page(tmp_path):
    d = tmp_path / "qp"
    d.mkdir()
    ws = T.Workspace(tmp_path, d)
    for metric in ("pct_cd4_of_live", "pct_cd8_of_live"):
        for g, xs in {"WT": [10, 11, 12], "KO": [20, 21, 23]}.items():
            for i, x in enumerate(xs):
                ws.store.number(f"flow/metric/{metric}/{g}{i}", x, "%", metric)
                ws.conditions[f"{g}{i}"] = {"genotype": g}
    ws.store.save()
    (d / "recipe.json").write_text(json.dumps({"conditions": ws.conditions}))
    m = F.build(d)
    a, b = m["shown"][:2]
    assert (_panel(m, a)["letter"], _panel(m, b)["letter"]) == ("A", "B")
    page = F.editor_page(d, m)
    lay = [{k: c[k] for k in ("id", "x_mm", "y_mm", "w_mm")} for c in page["cells"]][::-1]
    m2, _ = _save(d, {"layout": {"journal": "double", "panels": lay}})
    assert m2["shown"][:2] == [b, a] and _panel(m2, b)["letter"] == "A" and _panel(m2, a)["letter"] == "B"
    assert (d / F.OUT / "LEGENDS.md").read_text().index("**A. CD8") < (d / F.OUT / "LEGENDS.md").read_text().index("**B. CD4")
    m3, _ = _save(d, {"layout": {"journal": "double", "panels": lay}, "hidden": [a]})
    assert a not in m3["shown"] and [c["id"] for c in F.editor_page(d, m3)["cells"]] == [b]


def test_colour_blind_contrast_check():
    assert E.palette_check({c: c for c in E.OKABE_ITO})["ok"]
    bad = E.palette_check({"WT": "#D62728", "KO": "#2CA02C"})
    assert not bad["ok"] and bad["worst"]["vision"] == "deuteranopia" and "WT and KO" in bad["text"]
    same = E.palette_check({"WT": "#0072B2", "KO": "#0070B0"})
    assert not same["ok"] and same["worst"]["vision"] == "normal"


# ------------------------------------------------------------------ endpoints
def test_editor_endpoints(finished):  # noqa: F811
    c, jid, home = finished.c, finished.jid, finished.home
    st = c.get(f"/api/runs/{jid}/figure-editor").json()
    pid = next(p["id"] for p in st["panels"] if p["kind"] == "results")
    els = {e["id"]: e for e in next(p for p in st["panels"] if p["id"] == pid)["elements"]}
    assert "ba-ax0-ylabel" in els and st["history"]["current"] == 0 and st["page"]["cells"]
    assert all(x["ok"] for x in st["check"][:4]), st["check"]
    unit = E.unit_of(els["ba-ax0-ylabel"]["orig"])
    # refused: a data mark, text under 6 pt, a unit dropped
    r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"text": {pid: {"ba-ax0-data0": {"size": 9}}}}})
    assert r.status_code == 400 and "stored results" in r.json()["detail"]
    r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"text": {pid: {"ba-ax0-ylabel": {"size": 5}}}}})
    assert r.status_code == 400 and "6 pt" in r.json()["detail"]
    if unit:
        r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"text": {pid: {"ba-ax0-ylabel": {"text": "T"}}}}})
        assert r.status_code == 400 and unit in r.json()["detail"]
    label = f"T cells, edited ({unit})" if unit else "T cells, edited"
    edits = {"text": {pid: {"ba-ax0-ylabel": {"text": label, "size": 9}}}}
    r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": edits, "summary": "Y-axis label"})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["history"]["current"] == 1 and st["edits"]["text"][pid]["ba-ax0-ylabel"]["text"] == label
    svg_path = home / "runs" / jid / F.OUT / f"{pid}.svg"
    assert label in svg_path.read_text()
    # a colour set that fails colour-blind contrast is saved with a warning
    names = [s["name"] for s in st["series"]]
    if len(names) >= 2:
        bad = {names[0]: "#D62728", names[1]: "#2CA02C"}
        r = c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {**edits, "colors": bad}}).json()
        assert r["warnings"] and "hard to tell apart" in r["warnings"][0]
        assert not next(x for x in r["check"] if x.get("key") == "colors")["ok"]
        res = c.get(f"/api/runs/{jid}/results").json()
        for card in res["cards"]:                    # the Results cards use the edited colours too
            name = card["group"] if st["series_by"] == "group" else card["sample"]
            if name in bad:
                assert card["color"] == bad[name]
        c.post(f"/api/runs/{jid}/figure-edits/undo")
    # undo and redo
    st = c.post(f"/api/runs/{jid}/figure-edits/undo").json()
    assert st["history"]["current"] == 0 and label not in svg_path.read_text()
    st = c.post(f"/api/runs/{jid}/figure-edits/redo").json()
    assert st["history"]["current"] == 1 and label in svg_path.read_text()
    # export the page: SVG, PDF and PNG carry the edit
    r = c.post(f"/api/runs/{jid}/figure-editor/export").json()
    out = home / "runs" / jid / F.OUT
    assert label in (out / r["files"]["svg"]).read_text()
    assert label.split(" (")[0] in PdfReader(out / r["files"]["pdf"]).pages[0].extract_text().replace("\n", " ")
    assert c.get(r["urls"]["png"]).status_code == 200
    assert c.post(f"/api/runs/{jid}/figure-edits/undo").status_code == 200
    assert c.post(f"/api/runs/{jid}/figure-edits/undo").status_code == 409            # nothing left to undo


def test_new_version_of_the_analysis_keeps_figure_edits(finished):  # noqa: F811
    c, jid, key = finished.c, finished.jid, finished.key
    st = c.get(f"/api/runs/{jid}/figure-editor").json()
    pid = next(p["id"] for p in st["panels"] if p["kind"] == "results")
    orig = next(e for e in next(p for p in st["panels"] if p["id"] == pid)["elements"] if e["id"] == "ba-ax0-ylabel")
    unit = E.unit_of(orig["orig"])
    label = f"Edited T ({unit})" if unit else "Edited T"
    assert c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {"text": {pid: {"ba-ax0-ylabel": {"text": label}}}}}
                 ).status_code == 200
    c.post(f"/api/analyses/{key}/turns", json={"text": "Set the T cut to 600", "stage": "analysis"})
    assert _wait_edit(c, key)["status"] == "done"
    new = c.get(f"/api/analyses/{key}/versions").json()["run"]
    assert new != jid
    st2 = c.get(f"/api/runs/{new}/figure-editor").json()
    assert st2["edits"]["text"][pid]["ba-ax0-ylabel"]["text"] == label and st2["history"]["inherited_from"] == jid
    assert label in (finished.home / "runs" / new / F.OUT / f"{pid}.svg").read_text()


def test_steps_without_a_figure_get_a_summary(finished):  # noqa: F811
    """'How it was analyzed': a step that drew no figure (a combined population, the metric) shows its stored
    per-sample values in the samples' colours instead of a placeholder icon."""
    cards = finished.c.get(f"/api/runs/{finished.jid}/step-cards").json()["steps"]
    by_tool = {c["tool"]: c for c in cards if not c["thumb"]}
    live, metric = by_tool["flow_combine"]["summary"], by_tool["flow_metric"]["summary"]
    assert live["kind"] == "values" and "all events" in live["label"] and len(live["values"]) == 3
    assert metric["kind"] == "values" and len(metric["values"]) == 3 and all(v["color"] for v in metric["values"])
    assert metric["lo"] <= metric["hi"] and metric["text"].endswith("%")


def test_decorative_colours_keep_the_palette(tmp_path):
    """A series colour change recolours that series in every panel, not colours that stand for no group."""
    d = _run(tmp_path)
    F.build(d)
    st = {**F.load_style(d), "palette_colors": ["#D55E00"] + F.PALETTES["colorblind"][1:]}
    assert F.palette_of(st)[0] == "#D55E00" and F.base_palette(st)[0] == "#8C8C8C"
