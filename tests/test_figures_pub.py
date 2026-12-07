"""Publication figures: journal widths, significance brackets from the stored tests, readable labels, and
lettered composite figures (one analysis, or panels of several analyses in a project)."""

import json
import re

import pytest
from pypdf import PdfReader

from benchanalyst import figures as F
from benchanalyst import tools as T


def _run(tmp_path, groups, name="run", metric="pct_cd4_of_live", design="multi_group"):
    """A finished-looking run: one flow metric per sample, conditions, and the stored compare_groups result."""
    d = tmp_path / name
    d.mkdir()
    ws = T.Workspace(tmp_path, d)
    vals = {}
    for g, xs in groups.items():
        for i, x in enumerate(xs):
            s = f"{g}{i}"
            vals[s] = x
            ws.store.number(f"flow/metric/{metric}/{s}", x, "%", metric)
            ws.conditions[s] = {"treatment": g}
    text, err = T.execute(ws, "compare_groups", {"name": "cd4", "value_id": f"flow/metric/{metric}/{{sample}}",
                                                 "group_field": "treatment", "design": design,
                                                 "order": list(groups)})
    assert not err, text
    ws.store.save()
    (d / "recipe.json").write_text(json.dumps({"conditions": ws.conditions}))
    return d


def test_readable_labels():
    assert F.pretty("pct_cd4_of_live") == "CD4 (% of live)"
    assert F.pretty("pct_cd3_pos_of_singlets") == "CD3+ (% of singlets)"
    assert F.pretty("mfi_cd25") == "CD25 MFI"
    assert F.pretty("pct_ki67_of_cd8") == "Ki67 (% of CD8)"


def test_journal_width_and_custom(tmp_path):
    d = _run(tmp_path, {"ctrl": [10, 11, 12], "drug": [20, 21, 22]}, design="two_group")
    assert F.build(d, {"journal": "double"})["style"]["width_mm"] == 174
    st = F.build(d, {"width_mm": 100})["style"]
    assert st["journal"] == "custom" and st["width_mm"] == 100
    with pytest.raises(ValueError):
        F.build(d, {"journal": "poster"})


def test_two_group_bracket_and_stars(tmp_path):
    d = _run(tmp_path, {"ctrl": [10, 11, 12], "drug": [20, 21, 22]}, design="two_group")
    m = F.build(d, {"p_format": "stars"})
    p = next(x for x in m["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert p["title"] == "CD4 (% of live)"
    assert "Brackets: drug vs ctrl" in p["legend"] and "** P < 0.01" in p["legend"]
    svg = (d / p["files"]["svg"]).read_text()
    assert re.search(r">\*{2,4}<", svg)           # the stars are text in the SVG


def test_anova_tukey_brackets_exact_p_by_default(tmp_path):
    """Exact-P brackets for every tested pair by default (a non-significant pair keeps its P, research §3.1);
    'significant' draws only the pairs under 0.05."""
    d = _run(tmp_path, {"ctrl": [10, 10.5, 11, 9.5], "low": [10.2, 11, 10.4, 10.1], "high": [30, 31, 29, 32]})
    p = next(x for x in F.build(d)["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert "high vs ctrl" in p["legend"] and "high vs low" in p["legend"]
    assert "low vs ctrl, P = " in p["legend"] and "Tukey-adjusted" in p["legend"]
    p2 = next(x for x in F.build(d, {"brackets": "significant"})["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert "low vs ctrl" not in p2["legend"] and "high vs ctrl" in p2["legend"]
    p3 = next(x for x in F.build(d, {"brackets": "none"})["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert "Brackets" not in p3["legend"]


def test_composite_of_a_run(tmp_path):
    d = _run(tmp_path, {"ctrl": [10, 11, 12], "drug": [20, 21, 22]}, design="two_group")
    F.build(d, {"exclude_panels": []})
    r = F.compose_run(d, ["flow_pct_cd4_of_live", "flow_pct_cd4_of_live"], cols=2, journal="double")
    out = d / F.OUT
    svg = (out / "figure.svg").read_text()
    assert ">A</text>" in svg and ">B</text>" in svg
    ids = re.findall(r'\bid="([^"]+)"', svg)
    assert len(ids) == len(set(ids))            # the two copies' ids do not collide
    pdf = PdfReader(out / "figure.pdf").pages[0]
    assert abs(float(pdf.mediabox.width) - 174 / 25.4 * 72) < 2
    assert (out / "figure.png").stat().st_size > 5000
    assert r["width_mm"] == 174 and "(A)" in r["legend"] and "(B)" in r["legend"]
    assert all(x["scale"] > 0.9 for x in r["panels"]), r["panels"]     # redrawn at the column width, not shrunk
    assert r["smallest_font_pt"] >= F.MIN_PT        # the smallest text in the panels, at the printed size
    with pytest.raises(ValueError):
        F.compose_run(d, ["nope"])


def test_project_figure_across_runs(tmp_path):
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    _run(home / "runs", {"ctrl": [10, 11, 12], "drug": [20, 21, 22]}, name="r1", design="two_group")
    _run(home / "runs", {"ctrl": [5, 6, 7], "drug": [9, 9.5, 10]}, name="r2", design="two_group")
    for r in ("r1", "r2"):
        (home / "runs" / r / "report.md").write_text("done")
    proj = tmp_path / "proj"
    proj.mkdir()
    c = TestClient(create_app(home, AgentConfig(max_turns=5), client_factory=lambda: None))
    rid = c.post("/api/projects", json={"path": str(proj), "name": "P"}).json()["id"]
    res = c.post(f"/api/projects/{rid}/figure", json={
        "name": "Figure 2", "title": "CD4 in two experiments", "cols": 2,
        "items": [{"run": "r1", "panel": "flow_pct_cd4_of_live"}, {"run": "r2", "panel": "flow_pct_cd4_of_live"}]})
    assert res.status_code == 200, res.text
    j = res.json()
    assert j["files"]["svg"] == "Figure_2.svg" and (proj / "BenchAnalyst" / "figures" / "Figure_2.pdf").exists()
    assert c.get(j["urls"]["png"]).status_code == 200
    assert "Figure_2" in c.get(f"/api/projects/{rid}/figures").json()["figures"]
    assert c.post(f"/api/projects/{rid}/figure", json={"items": [{"run": "r1", "panel": "x"}]}).status_code == 400
    comp = c.post("/api/runs/r1/final-figures/composite", json={"cols": 1}).json()
    assert comp["cols"] == 1 and c.get(comp["urls"]["svg"]).status_code == 200
