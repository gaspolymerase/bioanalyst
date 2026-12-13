"""The redesigned experiment page: the overview's facts at a glance per assay family (on the demo data's shapes), the
title and question from the sheet, the assay picker's override, the start modes, the file previews and the
environment card's source."""

import json
import shutil
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst import exp_overview as xo
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from conftest import ScriptedClient

ELISA_SHEET = """# Sandwich ELISA, plate 2 (SoftMax Pro run of 3 March 2025)

One 96-well sandwich ELISA plate read at 450 nm with a 620 nm reference. `plate_OD.csv` holds each well's OD450
minus OD620; `layout.csv` is the plate map; `standards.csv` gives the standard concentrations in pg/mL.

Standards s1-s8 in triplicate: 2000 pg/mL, then 2-fold dilutions down to 31.25 pg/mL (s7); s8 is the zero standard.
Samples P1-P12 in triplicate, each diluted 1:5 before loading; one assay control ("Control") in triplicate.

Question: which samples are inside the quantifiable range of the standards,
and what are their concentrations?

Report each sample's concentration in `concentrations.csv`.
"""


def _elisa(d, sheet=ELISA_SHEET, standards=True):
    """An ELISA folder in the real demo's shape: a SoftMax Pro grid export, a plate-map grid, a standards table."""
    d.mkdir(parents=True)
    grid = [[""] * 12 for _ in range(8)]
    for r in range(8):
        for c in range(3):
            grid[r][c] = f"s{r + 1}"
    samples = [f"P{i}" for i in range(1, 13)]
    cells = [(r, c) for c in range(3, 12) for r in range(1, 7)]
    k = 0
    for s in samples:
        for _ in range(3):
            r, c = cells[k]
            grid[r][c] = s
            k += 1
    for _ in range(3):
        r, c = cells[k]
        grid[r][c] = "Control"
        k += 1
    head = "," + ",".join(str(i) for i in range(1, 13))
    rows = "ABCDEFGH"
    (d / "layout.csv").write_text(head + "\n" + "\n".join(f"{rows[r]}," + ",".join(grid[r]) for r in range(8)) + "\n")
    rng = np.random.default_rng(0)
    vals = "\n".join(f"{rows[r]}," + ",".join(f"{v:.4f}" for v in rng.uniform(0.02, 2.5, 12)) for r in range(8))
    (d / "plate_OD.csv").write_text('"Plate2 (SoftMax Pro), endpoint absorbance"\nOD450 - OD620 (reference wavelength '
                                    f'subtracted)\n{head}\n{vals}\n')
    if standards:
        concs = [2000, 1000, 500, 250, 125, 62.5, 31.25, 0]
        (d / "standards.csv").write_text("label,conc\n" + "\n".join(f"s{i + 1},{c}" for i, c in enumerate(concs)) + "\n")
    (d / "experiment.md").write_text(sheet)
    (d / "SOURCE.md").write_text("# Source\n\nMade up for the test.\n")
    return d


def _scrna(d):
    import anndata
    import pandas as pd
    d.mkdir(parents=True)
    rng = np.random.default_rng(1)
    donors = [f"D{i}" for i in range(1, 7)]
    obs = pd.DataFrame({"donor_id": rng.choice(donors, 300), "sex": "female"})
    obs["disease"] = np.where(obs["donor_id"].isin(["D1", "D2", "D3", "D4"]), "cystic fibrosis", "normal")
    obs.index = [f"c{i}" for i in range(300)]
    a = anndata.AnnData(X=rng.poisson(1, (300, 50)).astype(np.float32), obs=obs,
                        var=pd.DataFrame(index=[f"G{i}" for i in range(50)]))
    a.write_h5ad(d / "lavage.h5ad")
    (d / "experiment.md").write_text("# Lavage cells, CF vs controls (scRNA-seq)\n\n`lavage.h5ad`: single-cell counts; "
                                     "samples are the `donor_id` column.\n\nQuestion: which cell types differ?\n")
    return d


# ------------------------------------------------------------------ the sheet: title, date, question
def test_title_date_and_question_from_the_sheet():
    t = xo.sheet_title(ELISA_SHEET, "folder")
    assert t == {"title": "Sandwich ELISA, plate 2", "date": "SoftMax Pro run of 3 March 2025", "source": "sheet"}
    # a parenthetical without a date stays in the title; a Date: line is the date
    t = xo.sheet_title("# qPCR: MT7 (Yuan 2006 run)\n\nDate: 2024-05-01\n", "f")
    assert t["title"] == "qPCR: MT7 (Yuan 2006 run)" and t["date"] == "2024-05-01"
    assert xo.sheet_title("No heading here.\n", "02-elisa") == {"title": "02-elisa", "date": None, "source": "folder"}
    assert xo.sheet_title("", "02-elisa")["title"] == "02-elisa"
    assert xo.sheet_question(ELISA_SHEET) == ("Which samples are inside the quantifiable range of the standards, and "
                                              "what are their concentrations?")
    assert xo.sheet_question("# T\n\n## Question\n\nDoes **drug X** lower IL-6?\n\nReport it.\n") == \
        "Does drug X lower IL-6?"
    assert xo.sheet_question("# T\n\nReport the cells.\n") is None
    html = xo.render_sheet(ELISA_SHEET)
    assert "Sandwich ELISA" not in html and "quantifiable" not in html          # title and question shown above it
    assert "<code>layout.csv</code>" in html and '<span class="xp-lbl">Report</span> Each' in html
    assert "&lt;script" in xo.render_sheet("# T\n\n<script>alert(1)</script>\n")  # raw HTML is escaped


def test_a_folder_without_a_sheet(flow_dir, tmp_path):
    d = tmp_path / "2026-11-21 new cohort"
    d.mkdir()
    shutil.copy(flow_dir.path / "s1.fcs", d / "n1.fcs")
    o = xo.overview(d)
    assert (o["title"], o["title_source"], o["sheet"], o["question"], o["sheet_html"]) == \
        ("2026-11-21 new cohort", "folder", None, None, "")
    assert o["assay"] == "flow" and o["facts"][0]["value"] == "1 FCS file"


def test_compress_and_join():
    assert xo.compress(["s1", "s2", "s3", "P1", "P2", "P3", "P4", "Control"]) == "s1–s3, P1–P4 and Control"
    assert xo.compress(["subject_05", "subject_06", "subject_09"]) == "subject_05, subject_06 and subject_09"
    assert xo.num(3000) == "3,000" and xo.num(46.875) == "46.9" and xo.num(0.025) == "0.025"


# ------------------------------------------------------------------ the facts at a glance, per assay family
def test_elisa_glance_on_the_demo_shape(tmp_path):
    d = _elisa(tmp_path / "02-elisa")
    o = xo.overview(d)
    assert o["title"] == "Sandwich ELISA, plate 2" and o["assay"] == "elisa" and o["confidence"] == "high"
    f = {x["key"]: x for x in o["facts"]}
    assert [x["label"] for x in o["facts"]] == ["Plate", "Standards", "Samples", "Controls"]
    assert (f["plate"]["value"], f["plate"]["detail"]) == ("96 wells", "OD450 − OD620, SoftMax Pro")
    assert (f["standards"]["value"], f["standards"]["detail"]) == ("8 levels, in triplicate",
                                                                   "2,000 → 31.2 pg/mL, plus a zero")
    assert (f["samples"]["value"], f["samples"]["detail"]) == ("12, in triplicate", "P1–P12, diluted 1:5")
    assert (f["controls"]["value"], f["controls"]["detail"]) == ("1 control", "“Control”, in triplicate")
    assert o["why"] == ("Why ELISA: 3 plate files, a plate map naming s1–s8, P1–P12 and Control, and the sheet says "
                        "ELISA.")
    pl = o["plate"]
    assert pl["size"] == 96 and pl["rows"] == list("ABCDEFGH") and pl["cols"] == list(range(1, 13))
    assert pl["wells"]["A1"] == {"name": "s1", "role": "standard", "shade": 0.0}
    assert pl["wells"]["H1"]["shade"] == 1.0 and pl["wells"]["B4"]["role"] == "sample"
    assert [(x["role"], x["wells"]) for x in pl["legend"]] == [("standard", 24), ("sample", 36), ("control", 3),
                                                              ("empty", 33)]
    groups = {g["group"]: [(x["name"], x["role"]) for x in g["files"]] for g in o["files"]}
    assert groups == {"data": [("plate_OD.csv", "Plate reads")], "map": [("layout.csv", "Plate map")],
                      "standards": [("standards.csv", "Standards")], "sheet": [("experiment.md", "Experiment sheet")],
                      "notes": [("SOURCE.md", "Source and licence")]}


def test_a_fact_the_files_do_not_give_is_not_stated(tmp_path):
    sheet = "# Plate\n\nOne ELISA plate of samples.\n"
    d = _elisa(tmp_path / "bare", sheet=sheet, standards=False)
    (d / "plate_OD.csv").write_text("," + ",".join(str(i) for i in range(1, 13)) + "\n"
                                    + "\n".join(f"{r}," + ",".join(["0.1"] * 12) for r in "ABCDEFGH") + "\n")
    f = {x["key"]: x for x in xo.overview(d)["facts"]}
    assert f["plate"]["value"] == "96 wells" and f["plate"]["detail"] == "read not stated"
    # without a standards table or the word "standard" in the sheet, s1-s8 are not called standards
    assert f["standards"]["missing"] and f["standards"]["value"] == "Not stated"
    assert f["samples"]["detail"].startswith("P1–P12") and "diluted" not in f["samples"]["detail"]


def test_flow_glance(flow_dir):
    f = {x["key"]: x for x in xo.overview(flow_dir.path)["facts"]}
    assert f["files"]["value"] == "3 FCS files" and f["files"]["detail"] == "s1, s2, s3"
    assert f["events"]["value"] == "4,000 per file" and f["events"]["detail"] == "12,000 in all"
    assert f["panel"]["value"] == "3 stains" and f["panel"]["detail"] == "CD3, CD19, PI"
    assert f["cytometer"]["value"] == "test"                       # no groups named: the cytometer instead


def test_scrna_glance(tmp_path):
    o = xo.overview(_scrna(tmp_path / "08-scrna"))
    f = {x["key"]: x for x in o["facts"]}
    assert (f["cells"]["value"], f["genes"]["value"], f["donors"]["value"]) == ("300", "50", "6")
    assert f["donors"]["label"] == "Donors" and f["donors"]["detail"] == "the donor_id column"
    assert f["conditions"]["value"] == "2 conditions"
    assert f["conditions"]["detail"] == "cystic fibrosis (4 donors), normal (2); the disease column"
    assert o["plate"] is None and o["question"] == "Which cell types differ?"


def test_other_families_give_their_own_facts(tmp_path):
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    make_run(tmp_path / "qpcr", seed=1)
    q = xo.overview(tmp_path / "qpcr")
    assert q["assay"] == "qpcr" and [x["label"] for x in q["facts"]][:3] == ["Plate", "Targets", "Samples"]
    assert not {x["key"]: x for x in q["facts"]}["targets"]["missing"]
    make_task(tmp_path / "viability", seed=1, parts=("viability",))
    v = xo.overview(tmp_path / "viability")
    assert v["assay"] == "platereader" and v["facts"][0]["label"] == "Plate" and v["plate"]
    # the same folder read as another assay (the scientist's choice) gives that family's facts
    assert xo.overview(tmp_path / "viability", assay="flow")["facts"][0]["label"] == "Files"


# ------------------------------------------------------------------ the web routes
def _client(tmp_path, root, steps=None):
    client = ScriptedClient(steps or [[("list_files", {})], [("finish", {"report": "Looked at the files."})]])
    app = create_app(tmp_path / "home", AgentConfig(max_turns=6), client_factory=lambda: client)
    c = TestClient(app)
    p = c.post("/api/projects", json={"path": str(root), "name": "Demo"}).json()
    exps = {e["name"]: e["id"] for e in c.get(f"/api/projects/{p['id']}").json()["experiments"]}
    return c, exps, client


def test_overview_route_and_the_assay_picker_override(tmp_path):
    root = tmp_path / "share"
    _elisa(root / "02-elisa")
    c, exps, _ = _client(tmp_path, root)
    eid = exps["02-elisa"]
    o = c.get(f"/api/library/experiments/{eid}/overview").json()
    assert o["title"] == "Sandwich ELISA, plate 2" and o["assay"] == o["detected"] == "elisa" and o["override"] is None
    assert o["results_inside"] and o["results_dir"].endswith("02-elisa/BenchAnalyst")
    assert "flow" in o["supported"] and "other" in o["supported"] and o["supported"][-1] == "other"
    # "Use Flow cytometry" in the picker: the same assay-override API; the page then reads the files as flow
    assert c.put(f"/api/library/experiments/{eid}/assay", json={"assay": "flow"}).json()["override"] == "flow"
    o2 = c.get(f"/api/library/experiments/{eid}/overview").json()
    assert o2["assay"] == "flow" and o2["detected"] == "elisa" and o2["override"] == "flow"
    assert o2["facts"][0]["label"] == "Files" and o2["plate"] is None
    # "Something else" is a choice too; the agent is told to plan from the sheet
    assert c.put(f"/api/library/experiments/{eid}/assay", json={"assay": "other"}).json()["override"] == "other"
    assert c.get(f"/api/library/experiments/{eid}/overview").json()["assay_name"] == "Something else"
    assert c.put(f"/api/library/experiments/{eid}/assay", json={"assay": "nonsense"}).status_code == 400
    # back to the detected assay
    assert c.put(f"/api/library/experiments/{eid}/assay", json={"assay": None}).json()["override"] is None
    assert c.get(f"/api/library/experiments/{eid}/overview").json()["assay"] == "elisa"
    assert c.get("/api/library/experiments/nope/overview").status_code == 404


def test_previews_of_the_experiment_files(tmp_path, flow_dir):
    root = tmp_path / "share"
    _elisa(root / "02-elisa")
    shutil.copytree(flow_dir.path, root / "flow")
    c, exps, _ = _client(tmp_path, root)
    eid = exps["02-elisa"]
    t = c.get(f"/api/library/experiments/{eid}/preview/info", params={"path": "experiment.md"}).json()
    assert t["type"] == "text" and "<code>layout.csv</code>" in t["html"]
    p = c.get(f"/api/library/experiments/{eid}/preview/info", params={"path": "plate_OD.csv"}).json()
    assert p["kind"] == "plate" and p["plate"]["rows"][0] == "A"
    for bad in ("../02-elisa/experiment.md", "/etc/passwd", "BenchAnalyst/x", ".hidden"):
        assert c.get(f"/api/library/experiments/{eid}/preview/info", params={"path": bad}).status_code == 404
    png = c.get(f"/api/library/experiments/{exps['flow']}/preview/image", params={"path": "s1.fcs"})
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"


def _wait(c, jid, until, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = c.get(f"/api/runs/{jid}").json()
        if until(st):
            return st
        time.sleep(0.05)
    raise AssertionError(f"run {jid}: {st['status']}")


def test_start_modes_pass_through(tmp_path, flow_dir):
    root = tmp_path / "share"
    shutil.copytree(flow_dir.path, root / "flow")
    c, exps, _ = _client(tmp_path, root)
    eid = exps["flow"]
    base = f"/api/library/experiments/{eid}/runs"
    # Auto: the AI decides everything: no checkpoints, no questions
    jid = c.post(base, json={"title": "auto", "mode": "auto"}).json()["id"]
    _wait(c, jid, lambda s: s["status"] in ("finished", "stopped", "error"))
    meta = json.loads((root / "flow" / "BenchAnalyst" / "runs" / jid / "meta.json").read_text())
    assert meta["checkpoints"] is False and meta["settings"]["agent.ask_questions"] is False
    # With the AI: the Labeling and Plan checkpoints are on, and it may ask
    jid = c.post(base, json={"title": "assisted", "mode": "assisted"}).json()["id"]
    _wait(c, jid, lambda s: s["status"] in ("finished", "stopped", "error"))
    meta = json.loads((root / "flow" / "BenchAnalyst" / "runs" / jid / "meta.json").read_text())
    assert meta["checkpoints"] is True and meta["settings"].get("agent.ask_questions", True) is True
    # By hand: the bench opens on the experiment's files; the analysis is kept with the experiment and in its log
    r = c.post(base, json={"title": "by hand", "mode": "manual"}).json()
    assert r["manual"] is True
    assert (root / "flow" / "BenchAnalyst" / "runs" / r["id"] / "manual.json").exists()
    assert c.get(f"/api/manual/{r['id']}").status_code == 200
    x = c.get(f"/api/library/experiments/{eid}").json()
    assert r["id"] in [run["id"] for run in x["runs"]]
    assert any(e["kind"] == "run_started" and e.get("mode") == "manual" for e in x["log"])
    # the existing calls keep working without a mode (guided), and an unknown mode is refused
    jid = c.post(base, json={"title": "plain"}).json()["id"]
    assert jid
    assert c.post(base, json={"mode": "sideways"}).status_code == 400


def test_environment_packages_now_and_for_a_run(tmp_path, flow_dir):
    root = tmp_path / "share"
    shutil.copytree(flow_dir.path, root / "flow")
    c, exps, _ = _client(tmp_path, root)
    env = c.get("/api/environment/packages").json()
    assert env["python"] and env["n_packages"] >= 20 and env["extensions"] == []
    names = [p["name"].lower() for p in env["packages"]]
    keys = [p for p in env["packages"] if p["key"]]
    assert keys and env["packages"][:len(keys)] == keys                # the key analysis packages first
    assert names.index("numpy") < names.index("pandas") and all(p["version"] for p in env["packages"])
    jid = c.post(f"/api/library/experiments/{exps['flow']}/runs", json={"mode": "auto"}).json()["id"]
    _wait(c, jid, lambda s: s["status"] in ("finished", "stopped", "error"))
    r = c.get(f"/api/runs/{jid}/environment/packages").json()
    assert r["recorded"] and r["same"] and r["python"] == env["python"]
    # a run recorded with another numpy: the card says it differs from now
    p = root / "flow" / "BenchAnalyst" / "runs" / jid / "environment.json"
    rec = json.loads(p.read_text())
    rec["installed"]["numpy"] = "1.0.0"
    p.write_text(json.dumps(rec))
    r = c.get(f"/api/runs/{jid}/environment/packages").json()
    assert not r["same"] and r["differs"]["changed"][0]["name"] == "numpy" and r["differs"]["changed"][0]["then"] == "1.0.0"
    assert c.get("/api/runs/nope/environment/packages").status_code == 404


@pytest.mark.parametrize("assay", ["ihc3d", "calcium", "westernblot", "gel", "survival", "bulkrna", "proteomics",
                                   "multiplex", "if", "ihc"])
def test_every_family_answers_without_guessing(tmp_path, assay):
    """Any assay a folder is read as gives facts (or says Not stated); none fails."""
    d = _elisa(tmp_path / "x")
    facts = xo.glance(assay, xo.detection(d), d, ELISA_SHEET)
    assert facts and all(f["value"] for f in facts)


def test_a_by_hand_analysis_stays_with_its_experiment_after_a_restart(tmp_path, flow_dir):
    # Found by hand on GDSC2 (2026-12-12): reopened after the server restarted, a by-hand analysis started on an
    # experiment page got a fresh job.json without its experiment and went to the Inbox.
    root = tmp_path / "share"
    shutil.copytree(flow_dir.path, root / "flow")
    c, exps, _ = _client(tmp_path, root)
    eid = exps["flow"]
    jid = c.post(f"/api/library/experiments/{eid}/runs", json={"title": "by hand", "mode": "manual"}).json()["id"]
    job_file = root / "flow" / "BenchAnalyst" / "runs" / jid / "job.json"
    before = json.loads(job_file.read_text())
    assert before["experiment"] == eid
    again = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=6)))      # the server restarted
    assert again.get(f"/api/manual/{jid}").status_code == 200
    after = json.loads(job_file.read_text())
    assert after["experiment"] == eid and after["started"] == before["started"]
    tree = again.get("/api/tree").json()
    assert jid not in [r for a in tree["inbox"] for r in a["runs"]]
    assert jid in [r for p in tree["projects"] for a in p["analyses"] for r in a["runs"]]


def test_continuing_an_experiments_analysis_by_hand_keeps_it_with_the_experiment(tmp_path, flow_dir):
    # Found by hand on GDSC2 (2026-12-12): "Continue by hand" (and Take over) made the new version in the Inbox.
    root = tmp_path / "share"
    shutil.copytree(flow_dir.path, root / "flow")
    c, exps, _ = _client(tmp_path, root)
    eid = exps["flow"]
    src = c.post(f"/api/library/experiments/{eid}/runs", json={"title": "AI", "mode": "auto"}).json()["id"]
    _wait(c, src, lambda s: s["status"] in ("finished", "stopped", "error"))
    r = c.post("/api/manual/from-run", json={"run": src}).json()
    assert r["manual"] is True
    rec = json.loads((root / "flow" / "BenchAnalyst" / "runs" / r["id"] / "job.json").read_text())
    assert rec["experiment"] == eid and rec["parent"] == src
    tree = c.get("/api/tree").json()
    assert r["id"] not in [x for a in tree["inbox"] for x in a["runs"]]
    assert r["id"] in [x for p in tree["projects"] for a in p["analyses"] for x in a["runs"]]
