"""The custom process by hand: a scientist writes a custom step in an analysis built by hand (form with a code editor,
inputs from the data, a dry run that stores nothing), and edits the code of a step the AI wrote, which makes a new
version. Their code is recorded as theirs (custom_step.REVIEWED_BY), with no review card and no "unreviewed"
finding; the values are still marked not validated."""

import json
from pathlib import Path

import pytest

from benchanalyst import agent
from benchanalyst import custom_step as cs
from benchanalyst import manual
from benchanalyst import revise
from benchanalyst import tools as T
from benchanalyst import web_custom
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.synth_seahorse import FILE, make_mito_stress
from conftest import ScriptedClient
from custom_scripts import MITO_CODE, PURPOSE, mito_steps

# the scientist's own small step: mean OCR per well over the first three measurements
MY_CODE = '''df = read_table("seahorse_mito_stress.csv")
df = df[df["Group"] != "Background"]
first = df[df["Measurement"] <= 3]
results["early_ocr"] = {w: float(v) for w, v in first.groupby("Well")["OCR"].mean().items()}
units["early_ocr"] = "pmol/min"
'''


@pytest.fixture
def seahorse(tmp_path):
    make_mito_stress(tmp_path / "data", seed=1)
    return tmp_path / "data"


def test_the_palette_offers_a_custom_step_with_a_code_editor_and_inputs_from_the_data(tmp_path, seahorse):
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    ops = {o["op"] for g in manual.palette() for st in g["stages"] for o in st["steps"]}
    assert "custom_step" in ops
    f = {p["key"]: p for p in manual.form_for(s.ws, "custom_step")["params"]}
    assert f["code"]["widget"] == "code"
    assert FILE in {c["value"] for c in f["inputs"]["data_choices"]}
    assert f["inputs"]["widget"] == "multi"


def test_a_step_the_scientist_writes_runs_as_theirs_with_no_review_and_no_unreviewed_finding(tmp_path, seahorse):
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    st = s.add("custom_step", {"name": "Early OCR", "purpose": "mean OCR before oligomycin", "code": MY_CODE,
                               "inputs": [FILE]}, actor="scientist")
    assert st, st
    store = ArtifactStore.load(tmp_path / "run")
    a = next(a for aid, a in store.items.items() if aid.startswith("custom/early_ocr/early_ocr/"))
    assert a.provenance["reviewed"] == "written by the scientist"
    assert a.provenance["validated"] is False
    assert not [f for f in s.ws.findings.items if f.code == "custom.unreviewed"]
    # the step is the scientist's in the recipe, and it replays from the files with the same result
    bad = s.rebuild()
    assert bad is None
    again = ArtifactStore.load(tmp_path / "run").get(a.id)
    assert again.value == pytest.approx(a.value)


def test_a_step_the_ai_added_by_hand_stays_unreviewed(tmp_path, seahorse):
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    s.add("custom_step", {"name": "early", "purpose": "p", "code": MY_CODE, "inputs": [FILE]}, actor="ai")
    a = next(a for aid, a in ArtifactStore.load(tmp_path / "run").items.items() if aid.startswith("custom/early/"))
    assert a.provenance["reviewed"].startswith("not reviewed")


def test_try_it_runs_the_code_once_and_stores_nothing(tmp_path, seahorse):
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    got = manual.look(s.ws, "custom_step", {"name": "early", "code": MY_CODE, "inputs": [FILE]})["custom"]
    assert got["dry_run"]["ok"], got
    keys = {n["key"] for n in got["dry_run"]["numbers"]}
    assert any(k.startswith("early_ocr/") for k in keys)
    assert not [aid for aid in ArtifactStore.load(tmp_path / "run").items if aid.startswith("custom/")]
    assert not s.steps
    bad = manual.look(s.ws, "custom_step", {"name": "early", "code": "results['x'] = 1/0", "inputs": []})["custom"]
    assert not bad["dry_run"]["ok"] and "ZeroDivisionError" in (bad["dry_run"]["error"] or "")
    empty = manual.look(s.ws, "custom_step", {"name": "early", "code": "  ", "inputs": []})["custom"]
    assert "empty" in empty["error"]


@pytest.fixture(scope="module")
def ai_run(tmp_path_factory):
    base = tmp_path_factory.mktemp("cbh")
    make_mito_stress(base / "data", seed=0)
    out = base / "run"
    meta = agent.analyze(base / "data", out, AgentConfig(max_turns=20), client=ScriptedClient(mito_steps()))
    assert meta["finished"], meta
    return out


def test_a_finished_runs_inputs_and_a_dry_run_of_edited_code(ai_run):
    ws = web_custom.run_workspace(ai_run)
    values = {c["value"] for c in cs.input_choices(ws)}
    assert FILE in values and any(v.startswith("table:") for v in values) is not None
    got = cs.try_code(ws, "mito_stress", MY_CODE, [FILE])
    assert got["dry_run"]["ok"] and (ai_run / got["dry_run"]["folder"]).is_dir()
    # nothing of the finished analysis changed: the try lives in its own folder, outside the stored artifacts
    assert not [aid for aid in ArtifactStore.load(ai_run).items if "early_ocr" in aid]


def test_editing_the_ais_code_makes_a_new_version_recorded_as_the_scientists(ai_run, tmp_path):
    edited = MITO_CODE + '\nresults["n_wells"] = int(len(set(df["Well"])))\n'
    change = {"kind": "custom_code", "target": "mito_stress", "code": edited}
    meta = revise.regate(ai_run, tmp_path / "v2", [change])
    assert meta["finished"], meta
    assert not [e for e in meta["errors"] if "no recorded" in e], meta["errors"]
    store = ArtifactStore.load(tmp_path / "v2")
    n = store.get("custom/mito_stress/n_wells")
    assert n is not None and n.value > 0
    assert n.provenance["reviewed"] == "edited by the scientist"
    # the old values are recomputed by the edited code, the same numbers where the code is the same
    old = ArtifactStore.load(ai_run).get("custom/mito_stress/basal/B02")
    assert store.get("custom/mito_stress/basal/B02").value == pytest.approx(old.value)
    assert "code edited by the scientist" in (tmp_path / "v2" / "report.md").read_text()
    # the version's trajectory carries the edited code, so it can be changed again the same way
    calls = [json.loads(json.loads(line)["tool_calls"][0]["function"]["arguments"])
             for line in (tmp_path / "v2" / "trajectory.jsonl").read_text().splitlines()
             if '"custom_step"' in line and '"tool_calls"' in line]
    assert calls and calls[0]["code"] == edited


def test_an_edit_for_a_step_that_is_not_there_is_reported(ai_run, tmp_path):
    meta = revise.regate(ai_run, tmp_path / "v3", [{"kind": "custom_code", "target": "nope", "code": "results['x']=1"}])
    assert any("nope" in e for e in meta["errors"]), meta["errors"]


def test_a_new_step_starts_from_a_template_that_runs(tmp_path, seahorse):
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    f = {p["key"]: p for p in manual.form_for(s.ws, "custom_step")["params"]}
    assert f["inputs"]["value"] == [FILE] and FILE in f["code"]["value"]
    got = manual.look(s.ws, "custom_step", {"name": f["name"]["value"], "code": f["code"]["value"],
                                            "inputs": f["inputs"]["value"]})["custom"]
    assert got["dry_run"]["ok"] and any(n["key"] == "rows" for n in got["dry_run"]["numbers"])


# ------------------------------------------------- a custom step's table as the file the sheet asks for
OCR_TABLE = '''df = read_table("seahorse_mito_stress.csv")
df = df[df["Group"] != "Background"]
t = df.groupby("Well", as_index=False)["OCR"].mean().rename(columns={"Well": "well", "OCR": "mean_ocr"})
t["first_letter"] = t["well"].str[0]
results["ocr"] = t
'''
OCR_SHEET = "Write `ocr.csv` with columns `well,mean_ocr`."


def test_a_custom_steps_table_is_written_as_the_file_the_sheet_asks_for(tmp_path, seahorse):
    # Found by hand on GDSC2 (2026-12-12): a 4PL fit written as a custom step stored its IC50 table, and Finish then
    # asked for ic50.csv, which only "a table of stored values" could write, one typed cell reference at a time.
    import pandas as pd
    from benchanalyst.outputs_check import check
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    s.add("custom_step", {"name": "ocr", "purpose": "mean OCR per well", "code": OCR_TABLE, "inputs": [FILE]},
          actor="scientist")
    assert "write_stored_table" in {o["op"] for g in manual.palette() for st in g["stages"] for o in st["steps"]}
    f = {p["key"]: p for p in manual.form_for(s.ws, "write_stored_table", sheet=OCR_SHEET)["params"]}
    assert f["filename"]["value"] == "ocr.csv"
    assert f["table"]["value"] == "custom/ocr/ocr" and "custom/ocr/ocr" in f["table"]["data_choices"]
    assert f["columns"]["value"] == ["well", "mean_ocr"]
    s.add("write_stored_table", {"filename": "ocr.csv", "table": "custom/ocr/ocr", "columns": ["well", "mean_ocr"]},
          actor="scientist")
    out = pd.read_csv(s.ws.out_dir / "ocr.csv")
    stored = ArtifactStore.load(tmp_path / "run").get("custom/ocr/ocr")
    full = pd.read_csv(tmp_path / "run" / stored.path)
    assert list(out.columns) == ["well", "mean_ocr"] and len(out) == len(full) > 0
    assert out.mean_ocr.tolist() == pytest.approx(full.mean_ocr.tolist())
    assert not check(OCR_SHEET, s.ws.out_dir)
    assert s.rebuild() is None and (s.ws.out_dir / "ocr.csv").is_file()


def test_writing_a_stored_table_refuses_a_table_or_column_that_is_not_there(tmp_path, seahorse):
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    s.add("custom_step", {"name": "ocr", "purpose": "p", "code": OCR_TABLE, "inputs": [FILE]}, actor="scientist")
    txt, err = T.execute(s.ws, "write_stored_table", {"filename": "x.csv", "table": "custom/ocr/nope"})
    assert err and "custom/ocr/ocr" in txt
    txt, err = T.execute(s.ws, "write_stored_table", {"filename": "x.csv", "table": "custom/ocr/ocr",
                                                      "columns": ["well", "ic50"]})
    assert err and "ic50" in txt and "mean_ocr" in txt
    txt, err = T.execute(s.ws, "write_stored_table", {"filename": "x.csv", "table": "[[custom/ocr/ocr]]"})
    assert not err and "not validated" in txt


def test_a_by_hand_report_states_the_custom_steps_values_and_links_them(tmp_path, seahorse):
    # Found by hand on GDSC2 (2026-12-12): the report said only "the stored results are listed per step in the
    # bench", and the app could not link its citations ("no matching agent trace"): Finish was not in the trajectory.
    from benchanalyst import web
    code = OCR_TABLE + 'results["wells"] = int(len(t))\nunits["wells"] = "wells"\n'
    s = manual.Session.create(tmp_path / "run", seahorse, title="t")
    s.add("custom_step", {"name": "ocr", "purpose": "Mean OCR per well. Background left out.", "code": code,
                          "inputs": [FILE]}, actor="scientist")
    s.add("write_stored_table", {"filename": "ocr.csv", "table": "custom/ocr/ocr"}, actor="scientist")
    for f in s.ws.findings.items:                       # the scientist handles the custom-step note
        s.ws.findings.acknowledged[s.ws.findings.key(f)] = "checked the code"
    s.finish(force=True)
    rep = (tmp_path / "run" / "report.md").read_text()
    wells = ArtifactStore.load(tmp_path / "run").get("custom/ocr/wells").value
    assert f"Custom step ocr (Mean OCR per well): wells {int(wells)} wells†" in rep
    assert "Files written: `ocr.csv`" in rep and "## Custom steps (not validated)" in rep
    raw = web.raw_report(tmp_path / "run")
    assert raw and "[[custom/ocr/wells]]" in raw
    html = web.cited_html(raw, rep, ArtifactStore.load(tmp_path / "run"))
    assert html and 'data-cite="custom/ocr/wells"' in html
    # a change opens the analysis again: the report and its finish call are gone until Finish
    s.undo()
    assert web.raw_report(tmp_path / "run") is None
