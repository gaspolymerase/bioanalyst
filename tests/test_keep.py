"""“Use this next time?” (keep.py, web_keep.py): which options each accepted change offers, lab defaults written and
logged with Undo, the composer's "always ..." mapped to one lab setting (or refused), workflows that keep the gates
and the figure page (a round trip that skips a panel the new run lacks), and lab styles saved from the inspector.
Nothing is kept silently, and no stored number changes."""

import json
import time

import pytest

from benchanalyst import edits as E
from benchanalyst import figedits as FE
from benchanalyst import figures as F
from benchanalyst import keep
from benchanalyst import settings as sett
from benchanalyst import settings_layout
from benchanalyst import workflows as W
from test_figure_system import _run, _stored
from test_phase2 import _wait, finished  # noqa: F401 - the finished-analysis fixture

FLOW_WF = [{"slug": "blood-t", "name": "Blood T cells", "assays": ["flow"]},
           {"slug": "qpcr-lps", "name": "qPCR LPS", "assays": ["qpcr"]}]


def _kinds(card):
    return [o["kind"] + (f":{o.get('mode')}" if o.get("mode") else "") for o in card["options"]]


# ------------------------------------------------------------------ which options a change offers
def test_figure_changes_offer_only_lab_default_and_workflow():
    c = keep.offer({"kind": "figure", "field": "palette", "value": "muted"}, {}, FLOW_WF, ["flow"])
    assert c["title"] == "Use this next time?" and c["what"] == "Palette: Tol muted"
    assert _kinds(c) == ["only", "lab_default", "workflow:choose"]
    d = c["options"][1]
    assert d["key"] == "figures.palette" and d["value"] == "muted" and not d["same"] and d["label"] == "Lab default"
    assert [w["slug"] for w in c["options"][2]["workflows"]] == ["blood-t"]          # workflows of the same assay
    same = keep.offer({"kind": "figure", "field": "palette", "value": "muted"}, {"figures.palette": "muted"})
    assert same["options"][1]["same"] and same["options"][1]["label"] == "Already the lab default"
    for field, value, key in (("preset", "nature", "figures.journal"), ("show_as", "box", "figures.show_as"),
                              ("error", "sem", "figures.error"), ("show_ns", True, "figures.show_ns")):
        o = keep.offer({"kind": "figure", "field": field, "value": value})["options"]
        assert o[1]["key"] == key and o[1]["value"] == value
    auto = keep.offer({"kind": "figure", "field": "show_as", "value": "auto"})
    assert _kinds(auto) == ["only", "workflow:choose"]                                   # "automatic" is no setting
    with pytest.raises(ValueError):
        keep.offer({"kind": "figure", "field": "font", "value": "Comic"})
    with pytest.raises(ValueError):
        keep.offer({"kind": "teleport"})


def test_gates_are_never_a_lab_default_but_a_workflow():
    ch = [{"gate": "T", "channel": "FL1-H", "threshold": 512.0}]
    c = keep.offer({"kind": "gates", "changes": ch, "label": "T gate"}, {}, FLOW_WF, ["flow"])
    assert _kinds(c) == ["only", "workflow:new", "workflow:update"]
    assert c["options"][1]["label"] == "Save as a workflow with these gates"
    assert c["options"][2]["label"] == "Update workflow “Blood T cells”" and c["options"][2]["slug"] == "blood-t"
    assert "never a lab default" in c["options"][0]["detail"]
    # a real setting in the changes (the arcsinh cofactor) is offered as a lab default too
    c2 = keep.offer({"kind": "gates", "changes": ch + [{"kind": "transform", "channel": "FL1-H", "cofactor": 150}]})
    assert [o["key"] for o in c2["options"] if o["kind"] == "lab_default"] == ["flow.transform_cofactor"]


def test_adjustments_map_to_real_settings_only():
    ch = [{"kind": "qpcr_method", "method": "pfaffl"}, {"kind": "qpcr_exclude_wells", "wells": ["A1"]},
          {"kind": "qpcr_reference_genes", "genes": ["GAPDH", "ACTB"]}]
    c = keep.offer({"kind": "adjust", "changes": ch}, {"qpcr.method": "livak"}, FLOW_WF, ["qpcr"])
    d = {o["key"]: o for o in c["options"] if o["kind"] == "lab_default"}
    assert set(d) == {"qpcr.method", "qpcr.reference_genes"}                           # wells are this data's
    assert d["qpcr.method"]["label"] == "Lab default: Relative quantification method Pfaffl"
    assert d["qpcr.method"]["old_words"] == "Livak (2^-ΔΔCt)"
    assert "workflow:new" in _kinds(c) and c["options"][-1]["slug"] == "qpcr-lps"
    got = dict(keep.settings_from_changes([
        {"kind": "blot_background", "method": "rolling_ball", "radius_px": 40},
        {"kind": "cells_threshold", "target": "GFP", "threshold": 0.08},
        {"kind": "cells_threshold", "target": "RFP", "threshold": 0.1},
        {"kind": "cells_flatfield", "flatfield": True}, {"kind": "plate_wells", "exclude_wells": ["A1"]},
        {"kind": "plate_ic50", "ic50": "absolute"}, {"kind": "qpcr_method", "method": "magic"}]))
    assert got == {"wb.background": "rolling_ball", "wb.rolling_ball_radius_px": 40, "ihc.flatfield": "on",
                   "platereader.ic50_type": "absolute", "ihc.marker_threshold": '{"GFP": 0.08, "RFP": 0.1}'}


def test_labeling_columns_offer_the_workflows_sheet_template():
    c = keep.offer({"kind": "labeling", "add": ["treatment"], "renamed": {"genotype": "strain"}}, {}, FLOW_WF, ["flow"])
    assert c["what"] == "Column “treatment” added; “genotype” renamed “strain”"
    assert _kinds(c) == ["only", "workflow:sheet", "workflow:new"]
    assert c["options"][1]["label"] == "Add these columns to the sheet template of “Blood T cells”"
    assert c["options"][1]["add"] == ["treatment"] and c["options"][1]["renamed"] == {"genotype": "strain"}


# ------------------------------------------------------------------ lab defaults: written, logged, undone
def test_lab_default_is_logged_and_undo_restores_the_old_value(tmp_path):
    home = tmp_path / "home"
    sett.save(home / "settings.json", {"qpcr.method": "livak"})
    e = keep.set_lab_default(home, "figures.palette", "muted", source="figures", run="r1", analysis="run:r1",
                             analysis_name="Blood T cells")
    assert sett.load(home / "settings.json") == {"qpcr.method": "livak", "figures.palette": "muted"}
    assert e["old"] is None and e["new"] == "muted" and e["what"] == "Palette: not set → Tol muted"
    assert e["who"] and e["analysis_name"] == "Blood T cells" and e["t"] > 0
    e2 = keep.set_lab_default(home, "qpcr.method", "pfaffl")
    assert [x["id"] for x in keep.KeptLog(home).entries()] == [e["id"], e2["id"]]
    u = keep.undo(home, e2["id"])
    assert u["undone"]["note"] == "Relative quantification method is Livak (2^-ΔΔCt) again"
    assert sett.load(home / "settings.json")["qpcr.method"] == "livak"
    keep.undo(home, e["id"])
    assert "figures.palette" not in sett.load(home / "settings.json")
    with pytest.raises(ValueError):
        keep.undo(home, e["id"])
    with pytest.raises(sett.SettingError):
        keep.set_lab_default(home, "figures.palette", "neon")
    with pytest.raises(sett.SettingError):
        keep.set_lab_default(home, "figures.font", "Comic")


def test_new_figure_settings_are_placed_and_read_by_new_figures(tmp_path):
    lay = settings_layout.layout()
    assert sorted(lay["rows"]) == sorted(s.key for s in sett.SCHEMA)
    for k in ("figures.journal", "figures.palette", "figures.show_as", "figures.error", "figures.show_ns"):
        assert lay["rows"][k]["category"] == "figures" and lay["rows"][k]["group"] == "New figures"
    eff = {s["key"]: s for s in sett.effective({})}
    assert eff["figures.palette"]["choice_labels"]["muted"] == "Tol muted"
    assert eff["figures.show_as"]["choice_labels"]["box"] == "Box + dots"
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    d = _run(home / "runs", groups={"WT": [10, 11, 12, 13], "KO": [20, 21, 23, 22]})
    before = _stored(d)
    m = F.build(d)
    p = next(x for x in m["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert m["style"]["palette"] == "colorblind" and "SD" in p["legend"] and p["meta"]["form"] == "dots"
    sett.save(home / "settings.json", {"figures.palette": "muted", "figures.error": "sem", "figures.show_as": "box"})
    m = F.build(d)
    p = next(x for x in m["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert m["style"]["palette"] == "muted" and m["style"]["error"] == "sem" and p["meta"]["form"] == "box"
    FE.save(d, FE.normalize({"show_as": {"*": "dots"}}), "dots here")
    m2 = F.build(d)
    p2 = next(x for x in m2["panels"] if x["id"] == "flow_pct_cd4_of_live")
    assert p2["meta"]["form"] == "dots" and "error bars, SEM" in p2["legend"]          # the figure's own choice wins
    assert _stored(d) == before


# ------------------------------------------------------------------ the composer: "always use Pfaffl"
@pytest.mark.parametrize("text,key,value", [
    ("always use Pfaffl", "qpcr.method", "pfaffl"),
    ("from now on use SEM", "figures.error", "sem"),
    ("always use SEM error bars", "figures.error", "sem"),
    ("by default show ns", "figures.show_ns", True),
    ("by default don't show ns", "figures.show_ns", False),
    ("next time use the Compact format", "figures.journal", "nature"),
    ("next time use the Science Advances format", "figures.journal", "sciadv"),
    ("always use Tol muted", "figures.palette", "muted"),
    ("make violin the default", "figures.show_as", "violin"),
    ("use a cofactor of 150 from now on", "flow.transform_cofactor", 150.0),
    ("always use rolling ball background on blots", "wb.background", "rolling_ball"),
])
def test_always_maps_to_one_setting(text, key, value):
    p = E.setting_proposal(text, {"qpcr.method": "livak"})
    assert (p["key"], p["value"], p["source"]) == (key, value, "rules")
    assert "nothing changes until you click" in p["detail"]


def test_always_wording_and_refusals():
    p = E.setting_proposal("always use Pfaffl", {"qpcr.method": "livak"})
    assert p["question"] == "Make Pfaffl the lab default for qPCR?" and p["old"] == "livak" and not p["figure"]
    assert E.setting_proposal("always use SEM error bars")["figure"]
    assert E.setting_proposal("make the T gate 500") is None                         # not an "always": a change
    assert E.setting_proposal("use SEM error bars") is None
    for text in ("always use the purple method", "always exclude s3", "always use none"):
        with pytest.raises(E.KeepRefused):
            E.setting_proposal(text)
    with pytest.raises(E.KeepRefused, match="outside"):
        E.setting_proposal("always use a cofactor of 99999")                         # out of the schema's range


def test_the_model_is_asked_only_when_the_words_find_nothing_and_is_checked():
    asked = []

    def model(answer):
        def ask(prompt):
            asked.append(prompt)
            return answer
        return ask
    assert E.setting_proposal("always use Pfaffl", ask_model=model('{"key": "figures.palette"}'))["key"] == "qpcr.method"
    assert not asked                                                                  # the schema's words sufficed
    p = E.setting_proposal("from now on quantify with the efficiency-free one",
                           ask_model=model('Sure: {"key": "qpcr.method", "value": "livak"}'))
    assert (p["key"], p["value"], p["source"]) == ("qpcr.method", "livak", "model") and asked
    with pytest.raises(E.KeepRefused, match="not a lab setting"):
        E.setting_proposal("always do the thing", ask_model=model('{"key": "agent.self_destruct", "value": true}'))
    with pytest.raises(E.KeepRefused, match="not a valid"):
        E.setting_proposal("always do the thing", ask_model=model('{"key": "qpcr.method", "value": "magic"}'))
    with pytest.raises(E.KeepRefused, match="not a lab setting"):
        E.setting_proposal("always do the thing", ask_model=model('{"key": "qpcr.reference_genes", "value": "X"}'))
    with pytest.raises(E.KeepRefused):
        E.setting_proposal("always do the thing", ask_model=model("no idea"))


# ------------------------------------------------------------------ workflows keep the figure page
def test_workflow_round_trip_keeps_the_figure_page_and_skips_a_missing_panel(tmp_path):
    src = _run(tmp_path, name="src", metrics=("pct_cd4_of_live", "pct_cd8_of_live"),
               groups={"WT": [10, 11, 12, 13], "KO": [20, 21, 23, 22]})
    m = F.build(src)
    ids = [p["id"] for p in m["panels"]]
    assert {"flow_pct_cd4_of_live", "flow_pct_cd8_of_live"} <= set(ids)
    ed = {"preset": "nature", "palette": "muted", "colors": {"KO": "#882255"},
          "show_as": {"flow_pct_cd4_of_live": "box", "flow_pct_cd8_of_live": "bar"},
          "details": {"*": {"error": "sem"}, "flow_pct_cd8_of_live": {"point_size": 5}},
          "layout": {"journal": "double", "panels": [{"id": "flow_pct_cd8_of_live", "x_mm": 0, "y_mm": 0, "w_mm": 89},
                                                     {"id": "flow_pct_cd4_of_live", "x_mm": 93, "y_mm": 0, "w_mm": 89}]},
          "text": {"flow_pct_cd4_of_live": {"ba-ax0-ylabel": {"size": 8}}}}
    clean, _ = FE.validate(ed, {p["id"]: p for p in m["panels"]}, series=["WT", "KO"], style=m["style"])
    FE.save(src, clean, "styled")
    page = W.figure_page(src)
    assert page["summary"] == "2 panels arranged · Compact format · Tol muted · bar + dots and others · SEM error bars · 1 group colour"
    assert "text" not in page and page["left_out"] == ["1 text edit (they name this analysis's own texts)"]
    assert page["panels"]["flow_pct_cd8_of_live"]["kind"] == "results"
    # the new run measured CD4 only: CD8's place and form are skipped and said; the rest is kept
    dst = _run(tmp_path, name="dst", groups={"WT": [11, 12, 13, 14], "KO": [19, 22, 24, 21]})
    before = _stored(dst)
    rec = W.apply_figure_page(dst, {"name": "Blood CD4", "slug": "blood-cd4", "figure_page": page})
    assert not rec.get("error") and rec["version"] == 1
    assert rec["notes"] == ["Panel “CD8 (% of live)” is not in this analysis: skipped"]
    got = FE.load(dst)
    assert got["preset"] == "nature" and got["palette"] == "muted" and got["colors"] == {"KO": "#882255"}
    assert got["show_as"] == {"flow_pct_cd4_of_live": "box"} and got["details"] == {"*": {"error": "sem"}}
    assert [c["id"] for c in got["layout"]["panels"]] == ["flow_pct_cd4_of_live"] and got["text"] == {}
    h = FE.history(dst)
    assert h["versions"][-1]["summary"] == ("Figure page from the workflow “Blood CD4”; skipped “CD8 (% of live)” "
                                            "(not in this analysis)")
    assert json.loads((dst / "final_figures" / "workflow_page.json").read_text())["workflow"] == "Blood CD4"
    m2 = F.build(dst)
    assert next(p for p in m2["panels"] if p["id"] == "flow_pct_cd4_of_live")["meta"]["form"] == "box"
    assert _stored(dst) == before                                                    # data marks never touched
    # a panel of the same kind takes a per-panel entry when the ids differ (one candidate, no entry of its own)
    other = _run(tmp_path, name="other", metrics=("pct_b_of_live",), groups={"WT": [1, 2, 3, 4], "KO": [5, 6, 7, 8]})
    m3 = F.build(other)
    ed3, notes = W.page_edits({"show_as": {"flow_pct_cd4_of_live": "box"},
                               "panels": {"flow_pct_cd4_of_live": {"kind": "results", "title": "CD4"}}}, m3)
    assert ed3["show_as"] == {"flow_pct_b_of_live": "box"} and "the same kind of panel" in notes[0]


def test_old_workflow_files_still_load(tmp_path):
    d = tmp_path / "home" / "workflows"
    d.mkdir(parents=True)
    (d / "old.json").write_text(json.dumps({"version": 1, "name": "Old", "slug": "old", "assays": ["flow"],
                                            "steps": ["gate"], "recipe": {}, "parameters": [], "created": 1.0}))
    ws = W.Workflows(tmp_path / "home")
    got = ws.get("old")
    assert got["version"] == 1 and got["figure_page"] is None and got["sheet_columns"] == [] and got["updates"] == []
    assert ws.list()[0]["figure_page"] is None and W.describe_page(None) == ""
    wf, backup = ws.add_sheet_columns("old", ["treatment"])
    assert wf["version"] == 2 and wf["sheet_columns"] == ["treatment"] and backup.exists()
    assert "Sample columns (one value per sample, in Labeling): treatment." in wf["sheet_template"]
    wf, _ = ws.add_sheet_columns("old", [], {"treatment": "drug"})
    assert wf["sheet_columns"] == ["drug"] and wf["sheet_template"].count("Sample columns") == 1


# ------------------------------------------------------------------ through the app
def test_keep_endpoints_lab_default_log_undo_and_the_composer(finished):  # noqa: F811
    c, jid, key = finished.c, finished.jid, finished.key
    card = c.post("/api/keep/offer", json={"change": {"kind": "figure", "field": "palette", "value": "muted"},
                                          "run": jid}).json()
    assert [o["kind"] for o in card["options"]] == ["only", "lab_default", "workflow"]
    r = c.post("/api/keep/default", json={"key": "figures.palette", "value": "muted", "run": jid, "source": "figures"}).json()
    assert r["lab"]["figures.palette"] == "muted" and r["entry"]["analysis_name"] == "Blood T cells"
    s = {x["key"]: x for x in c.get("/api/settings").json()["settings"]}
    assert s["figures.palette"]["pinned"] and s["figures.palette"]["value"] == "muted"
    assert c.post("/api/keep/default", json={"key": "figures.palette", "value": "neon"}).status_code == 400
    log = c.get("/api/keep/log").json()["entries"]
    assert log[0]["id"] == r["entry"]["id"] and log[0]["what"] == "Palette: not set → Tol muted"
    u = c.post(f"/api/keep/log/{log[0]['id']}/undo").json()
    assert "figures.palette" not in u["lab"] and u["entry"]["undone"]
    assert c.post(f"/api/keep/log/{log[0]['id']}/undo").status_code == 409
    assert c.post("/api/keep/log/nope/undo").status_code == 404
    # the composer: a proposal, nothing queued, nothing changed until the click
    v0 = c.get(f"/api/analyses/{key}/versions").json()
    t = c.post(f"/api/analyses/{key}/turns", json={"text": "always use SEM error bars", "stage": "figures"}).json()
    assert t["edit"] is None and t["keep"]["proposal"]["key"] == "figures.error"
    assert t["keep"]["proposal"]["question"] == "Make SEM the lab default for error bars?"
    assert c.get(f"/api/analyses/{key}/edit").json()["current"] is None
    assert "figures.error" not in c.get("/api/settings").json()["lab"]
    assert c.get(f"/api/analyses/{key}/versions").json() == v0
    bad = c.post(f"/api/analyses/{key}/turns", json={"text": "always use the purple method", "stage": "results"}).json()
    assert bad["keep"]["refused"] and bad["edit"] is None
    # "Make default" with apply_here: the lab default, and this analysis's figures (an edit version with undo)
    r = c.post("/api/keep/default", json={"key": "figures.error", "value": "sem", "run": jid, "source": "composer",
                                         "apply_here": True}).json()
    assert r["applied_here"] and c.get(f"/api/runs/{jid}/figure-editor").json()["edits"]["details"]["*"]["error"] == "sem"
    h = c.post("/api/keep/here", json={"run": jid, "key": "figures.palette", "value": "grayscale"}).json()
    ed = c.get(f"/api/runs/{jid}/figure-editor").json()
    assert ed["history"]["current"] == h["version"] and ed["edits"]["palette"] == "grayscale"
    assert "figures.palette" not in c.get("/api/settings").json()["lab"]              # this analysis only
    assert c.post("/api/keep/here", json={"run": jid, "key": "qpcr.method", "value": "pfaffl"}).status_code == 400


def test_save_and_update_a_workflow_with_the_gates_and_the_figure_page(finished):  # noqa: F811
    c, jid, home = finished.c, finished.jid, finished.home
    c.get(f"/api/runs/{jid}/figure-editor")
    ed = c.get(f"/api/runs/{jid}/figure-editor").json()["edits"]
    assert c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {**ed, "palette": "muted", "preset": "nature"},
                                                       "summary": "styled"}).status_code == 200
    old = c.post("/api/workflows", json={"run": jid, "name": "Blood T cells"}).json()
    assert old["version"] == 2 and "Tol muted" in old["figure_page"]["summary"]
    gate = c.get(f"/api/runs/{jid}/gates").json()["gates"]
    t = next(g for g in gate if g["name"] == "T")
    ch = [{"gate": "T", "channel": t["rules"][0]["channel"], "threshold": 512.0}]
    new = c.post(f"/api/runs/{jid}/regate", json={"changes": ch}).json()["id"]
    card = c.post("/api/keep/offer", json={"change": {"kind": "gates", "changes": ch}, "run": jid}).json()
    assert [o.get("mode") for o in card["options"]] == [None, "new", "update"] and card["options"][2]["slug"] == "blood-t-cells"
    # save a new workflow from the new version (the server waits for it), with its gates and figure page
    r = c.post("/api/keep/workflow", json={"run": new, "mode": "new", "name": "Blood T cells 512"}).json()
    wf = r["workflow"]
    p = next(x for x in wf["parameters"] if x["key"].startswith("gate:T:"))
    assert p["value"] == 512.0 and "Tol muted" in wf["figure_page"]["summary"]       # inherited from the parent
    assert r["entry"]["kind"] == "workflow_new" and "figure page" in r["entry"]["what"]
    assert c.post("/api/keep/workflow", json={"run": new, "mode": "new", "name": "Blood T cells 512"}).status_code == 409
    # update the old one: its steps take the new gate, the old file is kept for Undo
    u = c.post("/api/keep/workflow", json={"run": new, "mode": "update", "slug": "blood-t-cells"}).json()
    assert next(x for x in u["workflow"]["parameters"] if x["key"].startswith("gate:T:"))["value"] == 512.0
    assert u["workflow"]["name"] == "Blood T cells" and u["workflow"]["updates"][-1]["run"] == new
    page = c.get("/api/workflows/blood-t-cells").json()
    assert page["figure_page"]["summary"].startswith("Compact format") or "Compact format" in page["figure_page"]["summary"]
    c.post(f"/api/keep/log/{u['entry']['id']}/undo")
    back = c.get("/api/workflows/blood-t-cells").json()
    assert next(x for x in back["parameters"] if x["key"].startswith("gate:T:"))["value"] != 512.0
    c.post(f"/api/keep/log/{r['entry']['id']}/undo")
    assert c.get("/api/workflows/blood-t-cells-512").status_code == 404                 # a new one: removed
    # the sheet's columns
    s = c.post("/api/keep/workflow", json={"run": jid, "mode": "sheet", "slug": "blood-t-cells", "add": ["treatment"]}).json()
    assert "treatment" in s["workflow"]["sheet_columns"] and s["entry"]["kind"] == "workflow_sheet"
    assert (home / "kept_choices.json").exists()


def test_a_run_applied_from_a_workflow_starts_from_its_figure_page(finished, tmp_path):  # noqa: F811
    import shutil
    c, jid = finished.c, finished.jid
    ed = c.get(f"/api/runs/{jid}/figure-editor").json()["edits"]
    c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {**ed, "palette": "tol_bright",
                                                           "details": {"*": {"error": "sem"}}}, "summary": "look"})
    c.post("/api/workflows", json={"run": jid, "name": "Blood T look"})
    data = json.loads((finished.home / "runs" / jid / "meta.json").read_text())["data_dir"]
    root = tmp_path / "share"
    shutil.copytree(data, root / "exp2", ignore=shutil.ignore_patterns("BenchAnalyst"))
    c.post("/api/library/roots", json={"path": str(root)})
    eid = c.get("/api/library/experiments").json()["experiments"][0]["id"]
    rid = c.post(f"/api/library/experiments/{eid}/runs", json={"workflow": "blood-t-look", "mode": "replay"}).json()["id"]
    st = _wait(c, rid)
    assert st["status"] == "finished"
    got = c.get(f"/api/runs/{rid}/figure-editor").json()
    assert got["edits"]["palette"] == "tol_bright" and got["edits"]["details"]["*"]["error"] == "sem"
    assert "Blood T look" in got["history"]["versions"][-1]["summary"]
    assert any(r.get("key") == "workflow" and "Blood T look" in r["text"] for r in got["check"])
    c.post(f"/api/runs/{rid}/figure-edits/undo")                                     # undo: the default page
    assert c.get(f"/api/runs/{rid}/figure-editor").json()["edits"]["palette"] is None


def test_lab_styles_save_apply_rename_delete(finished):  # noqa: F811
    c, jid = finished.c, finished.jid
    st = c.get(f"/api/runs/{jid}/figure-editor").json()
    pid = next(p["id"] for p in st["panels"] if (p.get("meta") or {}).get("kind") == "results")
    c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {**st["edits"], "palette": "muted", "show_as": {"*": "bar"},
                                                           "details": {"*": {"error": "sem", "point_size": 5}}},
                                                "summary": "look"})
    assert c.post(f"/api/runs/{jid}/figure-styles", json={"name": " "}).status_code == 400
    r = c.post(f"/api/runs/{jid}/figure-styles", json={"name": "Muted bars", "include_format": True}).json()
    s = next(x for x in r["styles"] if x["slug"] == r["slug"])
    assert s["kind"] == "look" and s["provenance"] == "saved from Blood T cells" and s["palette"] == "muted"
    assert s["show_as"] == "bar" and s["details"] == {"error": "sem", "point_size": 5} and s["preset"] == "cell"
    r2 = c.post(f"/api/runs/{jid}/figure-styles", json={"name": "Muted bars"}).json()
    assert r2["slug"] == "muted-bars-2"                                               # never overwrites another
    # back to the default look, then apply the style: to one panel, then to every panel (each an edit version)
    c.put(f"/api/runs/{jid}/figure-edits", json={"edits": FE.empty(), "summary": "reset"})
    n0 = c.get(f"/api/runs/{jid}/figure-editor").json()["history"]["current"]
    one = c.post(f"/api/runs/{jid}/figure-styles/muted-bars/apply", json={"scope": pid}).json()
    assert one["history"]["current"] == n0 + 1 and one["edits"]["show_as"] == {pid: "bar"}
    assert one["edits"]["palette"] == "muted" and one["edits"]["lab_style"] == {"slug": "muted-bars", "name": "Muted bars"}
    allp = c.post(f"/api/runs/{jid}/figure-styles/muted-bars/apply", json={"scope": "*"}).json()
    assert allp["edits"]["show_as"] == {"*": "bar"} and allp["edits"]["details"]["*"]["error"] == "sem"
    assert allp["lab_style"]["name"] == "Muted bars"
    assert c.post(f"/api/runs/{jid}/figure-edits/undo").json()["edits"]["show_as"] == {pid: "bar"}
    # rename and delete
    names = [x["name"] for x in c.put("/api/figure-styles/muted-bars", json={"name": "Lab bars"}).json()["styles"]]
    assert "Lab bars" in names
    assert all(x["slug"] != "muted-bars" for x in c.delete("/api/figure-styles/muted-bars").json()["styles"])
    assert c.post(f"/api/runs/{jid}/figure-styles/muted-bars/apply", json={}).status_code == 404
    assert c.delete("/api/figure-styles/muted-bars").status_code == 404


def test_lab_styles_are_shared_through_a_library_root(finished, tmp_path):  # noqa: F811
    c, jid = finished.c, finished.jid
    root = tmp_path / "share"
    (root / "exp").mkdir(parents=True)
    rid = c.post("/api/library/roots", json={"path": str(root)}).json()["roots"][0]["id"]
    r = c.post(f"/api/runs/{jid}/figure-styles", json={"name": "Team look", "share_root": rid}).json()
    assert (root / "BenchAnalyst" / "figure_styles" / "team-look.json").exists()
    s = next(x for x in r["styles"] if x["slug"] == "team-look")
    assert s["shared"] and s["kind"] == "look"
    t0 = time.time()
    assert c.post(f"/api/runs/{jid}/figure-styles/team-look/apply", json={}).status_code == 200 and time.time() - t0 < 60
