"""The Labels board (design system 2): its column edits and the plate map's painted wells are ops on the sheet, checked
by the same rules as the table's edits, so the board, the plate and the table always agree."""

import time

import pytest
from fastapi.testclient import TestClient

from benchanalyst import labeling as lab
from benchanalyst.agent import AgentConfig
from benchanalyst.labelplate import plate_for, wells_of
from benchanalyst.web import create_app
from conftest import ScriptedClient

LABELS = {s: {"group": g, "replicate": "biological", "control": "none", "units": "", "pair": "",
              "fields": {"genotype": g}} for s, g in (("m1", "WT"), ("m2", "WT"), ("m3", "KO"), ("m4", "KO"))}


def _sheet():
    return lab.from_labels(LABELS)


def _rows(sh):
    return {s: dict(r) for s, r in sh["rows"].items()}


# ------------------------------------------------------------------ board moves are the table's edits
def test_board_moves_give_the_same_sheet_as_table_edits():
    sh = _sheet()
    # drag m1 and m3 to KO, m4 to "Not assigned", then set m2's role from the chip menu
    board = [{"op": "set", "field": "genotype", "samples": ["m1", "m3"], "value": "KO"},
             {"op": "clear", "field": "genotype", "samples": ["m4"]},
             {"op": "set", "field": "control", "samples": ["m2"], "value": "unstained"}]
    # the same edits typed into the table's cells one by one
    table = [{"op": "cell", "sample": "m1", "field": "genotype", "value": "KO"},
             {"op": "cell", "sample": "m4", "field": "genotype", "value": ""},
             {"op": "cell", "sample": "m2", "field": "control", "value": "unstained"}]
    a, ca, _ = lab.apply_ops(sh, board)
    b, cb, _ = lab.apply_ops(sh, table)
    assert _rows(a) == _rows(b) and lab.to_labels(a) == lab.to_labels(b)
    strip = lambda cs: sorted((c["sample"], c["field"], c["old"], c["new"]) for c in cs)  # noqa: E731
    assert strip(ca) == strip(cb) == [("m1", "genotype", "WT", "KO"), ("m2", "control", "none", "unstained"),
                                      ("m4", "genotype", "KO", "")]
    assert lab.to_labels(a)["m4"]["group"] == "" and lab.groups(a) == {"KO": 2}


def test_then_by_drop_sets_both_fields():
    sh, _, _ = lab.apply_ops(_sheet(), [{"op": "add_field", "field": "sex"}])
    # dropped into the WT column's "F" lane: one op per field
    new, changes, _ = lab.apply_ops(sh, [{"op": "set", "field": "genotype", "samples": ["m3"], "value": "WT"},
                                         {"op": "set", "field": "sex", "samples": ["m3"], "value": "F"}])
    assert new["rows"]["m3"]["genotype"] == "WT" and new["rows"]["m3"]["sex"] == "F"
    assert {(c["field"], c["new"]) for c in changes} == {("genotype", "WT"), ("sex", "F")}


# ------------------------------------------------------------------ column edits
def test_rename_column_is_a_change_of_every_sample_in_it():
    sh = _sheet()
    new, changes, fops = lab.apply_ops(sh, [{"op": "rename_value", "field": "genotype", "value": "wt",
                                             "to": "wild type"}])
    assert [(c["sample"], c["old"], c["new"]) for c in changes] == [("m1", "WT", "wild type"),
                                                                    ("m2", "WT", "wild type")]
    assert fops == [{"op": "rename_value", "field": "genotype", "value": "WT", "to": "wild type", "via": "sheet"}]
    # the same as setting each sample in the column, and the column keeps its place on the board
    same, _, _ = lab.apply_ops(sh, [{"op": "set", "field": "genotype", "samples": ["m1", "m2"], "value": "wild type"}])
    assert _rows(new) == _rows(same)
    assert lab.board_order(sh, "genotype") == ["KO", "WT"] and lab.board_order(new, "genotype") == ["KO", "wild type"]
    assert lab.to_labels(new)["m1"]["group"] == "wild type"
    # renamed onto another group: the two merge, spelled as the group already is
    merged, ch2, _ = lab.apply_ops(sh, [{"op": "rename_value", "field": "genotype", "value": "KO", "to": "wt"}])
    assert {merged["rows"][s]["genotype"] for s in merged["samples"]} == {"WT"} and len(ch2) == 2
    assert lab.board_order(merged, "genotype") == ["WT"]
    for bad in ({"op": "rename_value", "field": "genotype", "value": "HET", "to": "x"},
                {"op": "rename_value", "field": "genotype", "value": "WT", "to": ""},
                {"op": "rename_value", "field": "control", "value": "none", "to": "x"},
                {"op": "rename_value", "field": "genotype", "value": "WT", "to": "a\nb"}):
        with pytest.raises(lab.SheetError):
            lab.apply_ops(sh, [bad])


def test_add_and_remove_columns():
    sh = _sheet()
    new, changes, fops = lab.apply_ops(sh, [{"op": "add_value", "field": "genotype", "value": "HET"}])
    assert changes == [] and fops[0] == {"op": "add_value", "field": "genotype", "value": "HET", "via": "sheet"}
    assert lab.board_order(new, "genotype") == ["KO", "WT", "HET"]          # an empty group keeps its column
    with pytest.raises(lab.SheetError):
        lab.apply_ops(new, [{"op": "add_value", "field": "genotype", "value": "het"}])
    # a sheet saved with its declared groups reads them back (sheet.json keeps them)
    again = lab.from_labels(lab.to_labels(new), {"fields": new["fields"], "group_field": new["group_field"],
                                                 "levels": new["levels"]})
    assert lab.board_order(again, "genotype") == ["KO", "WT", "HET"]
    # moving a sample into it, then removing it: its samples go to "Not assigned"
    moved, _, _ = lab.apply_ops(new, [{"op": "set", "field": "genotype", "samples": ["m2"], "value": "HET"}])
    gone, ch, fops = lab.apply_ops(moved, [{"op": "remove_value", "field": "genotype", "value": "HET"}])
    assert [(c["sample"], c["old"], c["new"]) for c in ch] == [("m2", "HET", "")]
    assert lab.board_order(gone, "genotype") == ["KO", "WT"] and fops[0]["op"] == "remove_value"
    assert lab.to_labels(gone)["m2"]["group"] == ""
    # a renamed field carries its groups; a removed group of a field that is gone is dropped
    ren, _, _ = lab.apply_ops(new, [{"op": "rename_field", "field": "genotype", "to": "strain"}])
    assert lab.board_order(ren, "strain") == ["KO", "WT", "HET"]


def test_board_columns_of_doses_go_by_value():
    labels = {f"w{i}": {"group": "", "fields": {"dose": d}} for i, d in enumerate(["10", "0.3", "100", "3", "vehicle", "1"])}
    assert lab.board_order(lab.from_labels(labels), "dose") == ["0.3", "1", "3", "10", "100", "vehicle"]


def test_model_suggestions_end_when_a_column_edit_touches_them():
    sh = _sheet()
    sh["suggested"] = lab.suggested_all(sh)
    new, _, _ = lab.apply_ops(sh, [{"op": "rename_value", "field": "genotype", "value": "KO", "to": "Ifng KO"}])
    assert set(new["suggested"]) == {"m1", "m2"}                     # m3 and m4 were renamed: the scientist's now


# ------------------------------------------------------------------ plate painting
WELLS = {"A1": "m1", "A2": "m1", "A3": "m2", "B1": "STD1", "B2": "m3", "B3": "m4"}


def test_painted_wells_become_ops_on_their_samples():
    sh = _sheet()
    new, changes, _ = lab.apply_ops(sh, [{"op": "paint", "field": "genotype", "wells": ["a1", "A2", "B1", "B2"],
                                          "value": "HET"}], wells=WELLS)
    # m1 is in two wells but changes once; B1 holds a standard, which is not a sample of the sheet
    assert [(c["sample"], c["new"], c["via"]) for c in changes] == [("m1", "HET", "plate"), ("m3", "HET", "plate")]
    same, _, _ = lab.apply_ops(sh, [{"op": "set", "field": "genotype", "samples": ["m1", "m3"], "value": "HET"}])
    assert _rows(new) == _rows(same)
    cleared, ch, _ = lab.apply_ops(sh, [{"op": "paint", "field": "genotype", "wells": ["B3"], "value": ""}],
                                   wells=WELLS)
    assert ch[0]["sample"] == "m4" and ch[0]["new"] == ""
    for bad, wells in (({"op": "paint", "field": "genotype", "wells": ["H12"], "value": "WT"}, WELLS),
                       ({"op": "paint", "field": "genotype", "wells": ["B1"], "value": "WT"}, WELLS),
                       ({"op": "paint", "field": "strain", "wells": ["A1"], "value": "WT"}, WELLS),
                       ({"op": "paint", "field": "genotype", "wells": ["A1"], "value": "WT"}, None)):
        with pytest.raises(lab.SheetError):
            lab.apply_ops(sh, [bad], wells=wells)


def test_plate_maps_of_every_plate_assay(tmp_path):
    from benchanalyst.synth_elisa import make_plate as elisa
    from benchanalyst.synth_multiplex import make_plate as multiplex
    from benchanalyst.synth_qpcr import make_run as qpcr
    elisa(tmp_path / "elisa", seed=1)
    qpcr(tmp_path / "qpcr", seed=1)
    multiplex(tmp_path / "mplex", seed=1)
    for folder, assay, n_rows in (("elisa", "elisa", 8), ("qpcr", "qpcr", 16), ("mplex", "multiplex", 8),
                                  ("mplex", None, 8), ("qpcr", None, 16)):
        pm = plate_for(tmp_path / folder, assay)
        assert pm and len(pm["rows"]) == n_rows, (folder, assay)
        roles = {w["role"] for w in pm["wells"].values()}
        assert "sample" in roles and "standard" in roles, (folder, roles)
        samples = {w["name"] for w in pm["wells"].values() if w["role"] == "sample"}
        assert len(samples) >= 8 and all(wells_of(pm)[w] for w in pm["wells"] if pm["wells"][w]["name"])
    assert plate_for(tmp_path / "elisa", "flow") is None and plate_for(tmp_path / "nowhere", None) is None


# ------------------------------------------------------------------ through the web app
def _wait(c, jid, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        st = c.get(f"/api/runs/{jid}").json()
        if st["status"] in ("finished", "stopped", "error"):
            return st
        time.sleep(0.05)
    return st


def test_board_column_edits_through_the_web_app(flow_dir, tmp_path):
    from test_setup import _labeled_run
    app, c, jid, key, _ = _labeled_run(flow_dir, tmp_path)
    got = c.get(f"/api/runs/{jid}/sheet").json()
    assert got["board"] == {"genotype": ["KO", "WT"]}
    ops = [{"op": "add_value", "field": "genotype", "value": "HET"},
           {"op": "set", "field": "genotype", "samples": ["s3"], "value": "HET"},
           {"op": "rename_value", "field": "genotype", "value": "WT", "to": "wild type"}]
    pv = c.post(f"/api/runs/{jid}/sheet/preview", json={"ops": ops}).json()
    assert pv["board"]["genotype"] == ["KO", "wild type", "HET"]
    assert {(x["sample"], x["new"]) for x in pv["changes"]} == {("s3", "HET"), ("s1", "wild type")}
    assert c.post(f"/api/runs/{jid}/sheet/preview", json={"ops": [
        {"op": "paint", "field": "genotype", "wells": ["A1"], "value": "WT"}]}).status_code == 400   # no plate here
    r = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": ops}).json()
    assert r["applied"] and r["board"]["genotype"] == ["KO", "wild type", "HET"]
    assert "added the group HET" in r["edits"][0]["summary"] and "renamed the group WT" in r["edits"][0]["summary"]
    # the declared groups are saved with the version: removing HET keeps the order of the rest
    r2 = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": [
        {"op": "remove_value", "field": "genotype", "value": "HET"}]}).json()
    assert r2["board"]["genotype"] == ["KO", "wild type"] and r2["labels"]["s3"]["group"] == ""
    assert c.get(f"/api/runs/{jid}/sheet").json()["board"]["genotype"] == ["KO", "wild type"]


def test_plate_painting_through_the_web_app(tmp_path):
    from benchanalyst.synth_elisa import make_plate
    d = tmp_path / "elisa"
    make_plate(d, seed=7, dilution=2)
    (d / "task.md").unlink(missing_ok=True)
    (d / "experiment.md").write_text("# IL-6 in serum\n\nOne plate, 24 samples in duplicate.\n")
    steps = [[("read_file", {"name": "experiment.md"})],
             [("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv",
                                 "standards_file": "standards.csv", "dilution": 2, "name": "plate"})],
             [("record_conditions", {"conditions": {"S02": {"treatment": "vehicle"}}})],
             [("finish", {"report": "S02 read [[elisa/plate/S02/conc]]."})]]
    client = ScriptedClient(steps)
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(d)], "title": "IL-6"}).json()["id"]
    assert _wait(c, jid)["status"] == "finished"
    got = c.get(f"/api/runs/{jid}/sheet").json()
    pm = got["plate"]
    assert pm and pm["source"] == "layout.csv"
    by_sample = {}
    for w, v in pm["wells"].items():
        by_sample.setdefault(v["name"], []).append(w)
    s = next(x for x in got["sheet"]["samples"] if len(by_sample.get(x, [])) >= 2)
    std = next(w for w, v in pm["wells"].items() if v["role"] == "standard")
    pv = c.post(f"/api/runs/{jid}/sheet/preview", json={"ops": [
        {"op": "paint", "field": "treatment", "wells": [by_sample[s][0], std], "value": "LPS"}]}).json()
    assert [(x["sample"], x["new"], x["via"]) for x in pv["changes"]] == [(s, "LPS", "plate")]
    assert pv["sheet"]["rows"][s]["treatment"] == "LPS"           # every well of the sample: the plate redraws from it
    r = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": [
        {"op": "paint", "field": "treatment", "wells": [by_sample[s][0]], "value": "LPS"}]}).json()
    assert r["applied"] and r["edits"][0]["via"] == ["plate"]
    v = c.get(f"/api/analyses/{r['key']}/versions/{r['applied']}").json()
    assert v["labels"][s]["fields"]["treatment"] == "LPS"
    assert [x for x, lb in v["labels"].items() if (lb.get("fields") or {}).get("treatment") == "LPS"] == [s]
