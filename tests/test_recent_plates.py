"""Recent-paper evaluation fixes, plate assays: reader saturation inferred from the data (not a fixed 3.5 OD),
dose-in-rows workbooks without a plate map, multi-plate qPCR plate maps, bare xPONENT exports, the ELISA
extrapolated-top finding, and table writers that rename/reshape columns (tablecols)."""

import json

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_multiplex  # noqa: F401  (registers the multiplex_ tools)
import benchanalyst.tools_platereader  # noqa: F401  (registers the plate_ tools)
import benchanalyst.tools_qpcr  # noqa: F401  (registers the qpcr_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import multiplex as M
from benchanalyst.assays import platereader as pr
from benchanalyst.assays import qpcr
from benchanalyst.assays.elisa import ElisaPlate, four_pl
from benchanalyst.synth_multiplex import make_plate as make_mx_plate

DOSES = [0, 1.25, 2.5, 5, 10, 20, 40]


def _od(dose, ic50, top, rng, hill=1.5):
    v = top if dose == 0 else top / (1 + (dose / ic50) ** hill)
    return round(float(v * rng.lognormal(0, 0.02)), 4)


def _session(d, tmp):
    return pr.PlateSession(ArtifactStore(tmp / "store"), resolve=lambda n: d / n)


def _dose_plate(d, top, ic50=8.0, seed=0, overflow_vehicle=False):
    """A long-table plate (well, od) and map: vehicle + 6 doses in triplicate."""
    rng = np.random.default_rng(seed)
    wells = iter(f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13))
    reads, lay = [], []
    for dose in DOSES:
        for _ in range(3):
            w = next(wells)
            v = "OVRFLW" if (overflow_vehicle and dose == 0) else _od(dose, ic50, top, rng)
            reads.append({"well": w, "od": v})
            lay.append({"well": w, "role": "vehicle" if dose == 0 else "compound",
                        "name": "untreated" if dose == 0 else "DrugX", "conc": "" if dose == 0 else dose})
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(reads).to_csv(d / "reads.csv", index=False)
    pd.DataFrame(lay).to_csv(d / "map.csv", index=False)


# ------------------------------------------------------------------ 1. saturation
def test_plateau_and_export_ceilings():
    assert pr.plateau_ceiling([4.110, 4.153, 4.145, 4.202, 3.7, 2.1, 0.3]) is None      # a spread near 4: measured
    assert pr.plateau_ceiling([3.5, 3.5, 3.5, 3.1, 2.0, 0.4]) == 3.5                   # three clipped wells
    assert pr.plateau_ceiling([4.0, 4.0, 3.2, 1.0, 0.2]) == 4.0                        # two at a round ceiling
    assert pr.plateau_ceiling([3.917, 3.917, 3.2, 1.0, 0.2]) is None                   # two equal by chance
    assert pr.plateau_ceiling([1.2, 1.2, 1.2, 0.8, 0.1]) is None                       # low OD: not a ceiling
    assert pr.plateau_ceiling([65535, 65535, 40000, 1200, 300], "luminescence") == 65535


def test_high_od_vehicle_kept_flagged_and_fitted(tmp_path):
    """A modern reader reporting 4.1-4.2 OD (no overflow marker, no plateau) is a measurement: the old fixed 3.5
    OD ceiling dropped every vehicle well and dose_response raised 'no usable vehicle'."""
    d = tmp_path / "d"
    _dose_plate(d, top=4.15)
    s = _session(d, tmp_path)
    res = s.load("p", "map.csv", plate_file="reads.csv", readout="absorbance")
    assert res["saturated_wells"] == {} and res["reader_max_source"] == ["default ceiling"]
    codes = {f.code: f for f in s.findings}
    assert "plate.high_od" in codes and "plate.saturated_wells" not in codes
    c = s.dose_response("p")["compounds"][0]
    assert c["status"] == "ok" and 6.0 < c["ic50"] < 10.5
    # the analyst can still impose a ceiling; every vehicle well is then saturated: warn and degrade, not raise
    s2 = _session(d, tmp_path / "b")
    s2.load("p", "map.csv", plate_file="reads.csv", readout="absorbance", reader_max=3.5)
    c2 = s2.dose_response("p")["compounds"][0]
    assert c2["ic50"] is not None
    f = {f.code: f for f in s2.findings}["plate.vehicle_saturated"]
    assert f.severity == "warn" and len(f.evidence["wells"]) == 3


def test_export_stated_maximum_and_clipped_plateau(tmp_path):
    d = tmp_path / "d"
    _dose_plate(d, top=3.0)
    df = pd.read_csv(d / "reads.csv")
    df["od"] = df["od"].clip(upper=2.5)                      # a reader that clips at 2.5 OD
    df.to_csv(d / "reads.csv", index=False)
    clipped = sorted(df.loc[df.od == 2.5, "well"], key=pr.split_well)
    s = _session(d, tmp_path)
    res = s.load("p", "map.csv", plate_file="reads.csv")
    assert res["reader_max"] == 2.5 and res["reader_max_source"] == ["a plateau of identical top readings"]
    assert res["saturated_wells"]["signal"] == clipped and {"A1", "A2", "A3"} <= set(clipped)
    # a maximum stated in the export wins
    _dose_plate(tmp_path / "e", top=4.15)
    (tmp_path / "e" / "reads2.csv").write_text("Max OD,4.0\n" + (tmp_path / "e" / "reads.csv").read_text())
    s3 = _session(tmp_path / "e", tmp_path / "c")
    r3 = s3.load("p", "map.csv", plate_file="reads2.csv")
    assert r3["reader_max"] == 4.0 and r3["reader_max_source"] == ["maximum stated in the export"]
    assert len(r3["saturated_wells"]["signal"]) == 3


def test_overflow_vehicle_without_ceiling_still_raises(tmp_path):
    d = tmp_path / "d"
    _dose_plate(d, top=1.0, overflow_vehicle=True)
    s = _session(d, tmp_path)
    s.load("p", "map.csv", plate_file="reads.csv", readout="fluorescence")    # no ceiling for fluorescence
    with pytest.raises(pr.PlateError, match="no usable vehicle"):
        s.dose_response("p")


# ------------------------------------------------------------------ 2. dose-in-rows workbook
def _workbook(path, truth):
    """Two cell lines stacked, two time points side by side, two series per block (the second written '0 + 3'),
    titles above, and a second sheet of unrelated numbers that must not be read as dose blocks."""
    rng = np.random.default_rng(1)
    rows = [[""] * 9]
    for cell in ("LineA", "LineB"):
        rows.append([cell] + [""] * 8)
        rows.append(["24 hours of treatment", "", "", "", "", "48 hours of treatment", "", "", ""])
        for series, suffix in (("DrugX (uM)", ""), ("DrugX (uM) + Y (mM)", " + 3")):
            rows.append([series, "OD 450", "", "", "", series, "OD 450", "", ""])
            for dose in DOSES:
                r = []
                for t in (24, 48):
                    ic, top = truth[(cell, t, bool(suffix))]
                    r += [f"{dose:g}{suffix}"] + [_od(dose, ic, top, rng) for _ in range(3)] + [""]
                rows.append(r[:9])
            rows += [[""] * 9, [""] * 9]
    other = [["Cell cycle", "", "", ""], ["", "NC", "", ""], ["SubG1 (%)", 0.14, 0.21, 0.3],
             ["G1 (%)", 60.1, 63.3, 63.6], ["S (%)", 11.0, 11.9, 10.1], ["G2/M (%)", 28.7, 24.6, 26.0],
             ["", "", "", ""], ["Clones", 731, 769, 256], ["", 841, 836, 348], ["", 849, 719, 350]]
    with pd.ExcelWriter(path) as xw:
        pd.DataFrame(rows).replace("", None).to_excel(xw, sheet_name="Viability", header=False, index=False)
        pd.DataFrame(other).replace("", None).to_excel(xw, sheet_name="Other", header=False, index=False)


def test_dose_table_blocks_titles_and_ic50s(tmp_path):
    truth = {(c, t, y): (ic, top) for (c, t, y), (ic, top) in {
        ("LineA", 24, False): (25.0, 2.9), ("LineA", 24, True): (6.0, 2.8), ("LineA", 48, False): (15.0, 4.1),
        ("LineA", 48, True): (3.0, 4.2), ("LineB", 24, False): (20.0, 1.9), ("LineB", 24, True): (9.0, 1.9),
        ("LineB", 48, False): (7.0, 4.1), ("LineB", 48, True): (2.5, 4.1)}.items()}
    d = tmp_path / "d"
    d.mkdir()
    _workbook(d / "s1.xlsx", truth)
    blocks = pr.read_dose_table(d / "s1.xlsx")
    assert len(blocks) == 8 and {b["sheet"] for b in blocks} == {"Viability"}
    got = {(b["titles"][0], b["titles"][1][:2], b["compound"]) for b in blocks}
    assert ("LineB", "48", "DrugX + Y") in got and ("LineA", "24", "DrugX") in got
    b = next(b for b in blocks if b["titles"] == ["LineA", "48 hours of treatment"] and b["compound"] == "DrugX + Y")
    assert b["units"] == "uM" and [r[1] for r in b["rows"]] == DOSES and b["rows"][0][2] == "vehicle"
    assert len(b["rows"][0][3]) == 3

    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "plate_load_dose_table", {"file": "s1.xlsx"})
    assert not err, txt
    res = json.loads(txt)
    assert len(res["plates"]) == 8 and res["plates"][0]["replicates"] == 3
    assert not any(p["saturated_wells"] for p in res["plates"])          # 4.1-4.2 OD kept (flagged)
    for p in res["plates"]:
        txt, err = T.execute(ws, "plate_dose_response", {"plate": p["plate"]})
        assert not err, txt
    txt, err = T.execute(ws, "plate_write_table", {
        "filename": "ic50.csv", "what": "ic50",
        "columns": [{"cell_line": "title_1"}, {"time_h": "title_2_value"}, {"treatment": "series"},
                    {"ic50_uM": "ic50|round:3"}, "hill", "r2", "n_doses"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "ic50.csv")
    assert list(out.columns) == ["cell_line", "time_h", "treatment", "ic50_uM", "hill", "r2", "n_doses"]
    assert len(out) == 8
    for r in out.itertuples():
        ic, _ = truth[(r.cell_line, int(r.time_h), "+" in r.treatment)]
        assert abs(r.ic50_uM - ic) / ic < 0.25, (r, ic)
    txt, err = T.execute(ws, "plate_write_table", {"filename": "via.csv", "what": "doses", "columns": [
        {"cell_line": "title_1"}, {"cddp_uM": "conc"}, {"viability_pct_mean": "mean_pct"}, "sd_pct", "wells|first"]})
    assert not err, txt
    via = pd.read_csv(ws.out_dir / "via.csv")
    assert len(via) == 8 * 7 and (via[via.cddp_uM == 0]["viability_pct_mean"].round(6) == 100).all()
    assert list(via.columns)[-1] == "wells"
    # no edge-effect check on wells that are only reading order
    assert not any(f.code == "plate.edge_effect" for f in ws.findings.items)


def test_dose_table_needs_a_dose_column(tmp_path):
    (tmp_path / "x.csv").write_text("a,b,c\n1,5,3\n2,1,7\n")
    with pytest.raises(pr.PlateError, match="no dose block"):
        pr.read_dose_table(tmp_path / "x.csv")


# ------------------------------------------------------------------ 3. qPCR plate maps keyed by (plate, well)
def _qpcr_plates(d, with_plate_col=True):
    d.mkdir(parents=True, exist_ok=True)
    pm = ["Plate,Well,Sample" if with_plate_col else "Well,Sample"]
    for plate, samples in (("plate4", ["ctl", "kd"]), ("plate7", ["ctl2", "kd2"])):
        lines = ["Well,Target,Cq"]
        for i, smp in enumerate(samples):
            for k, (tg, ct) in enumerate((("Ref", 20.0), ("X", 24.0 + 2 * i))):
                for r in range(2):
                    w = f"{'AB'[i]}{k * 2 + r + 1}"
                    lines.append(f"{w},{tg},{ct + 0.02 * r}")
                    pm.append((f"Plate {plate[-1]}," if with_plate_col else "") + f"{w},{smp}")
        (d / f"{plate}.csv").write_text("\n".join(lines) + "\n")
    (d / "map.csv").write_text("\n".join(pm) + "\n")


def test_qpcr_plate_map_keyed_by_plate_and_well(tmp_path):
    _qpcr_plates(tmp_path / "d")
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["plate4.csv", "plate7.csv"], lambda n: tmp_path / "d" / n, plate_map="map.csv")
    w = s.wells.set_index("well")["sample"]
    assert w["plate4:A1"] == "ctl" and w["plate7:A1"] == "ctl2" and w["plate7:B3"] == "kd2"
    assert s.sample_names() == ["ctl", "ctl2", "kd", "kd2"]
    # a map without a plate column that lists a well twice with different contents is flagged
    _qpcr_plates(tmp_path / "e", with_plate_col=False)
    s2 = qpcr.QpcrSession(ArtifactStore(tmp_path / "o2"))
    s2.load(["plate4.csv", "plate7.csv"], lambda n: tmp_path / "e" / n, plate_map="map.csv")
    assert any(f.code == "qpcr.plate_map_duplicate_wells" for f in s2.findings)


def test_match_map_plates_by_name_and_number():
    al = {"plate4": {"plate4", "plate4.csv"}, "run_7_export": {"run_7_export", "run_7_export.xlsx"}}
    m = qpcr._match_map_plates(["Plate 4", "7", "plate4.csv", "9"], al)
    assert m == {"Plate 4": "plate4", "7": "run_7_export", "plate4.csv": "plate4"}


def test_qpcr_write_table_columns_list_and_dict(tmp_path):
    _qpcr_plates(tmp_path / "d")
    ws = T.Workspace(tmp_path / "d", tmp_path / "run")
    txt, err = T.execute(ws, "qpcr_load", {"files": ["plate4.csv", "plate7.csv"], "plate_map": "map.csv"})
    assert not err, txt
    txt, err = T.execute(ws, "qpcr_write_table", {"filename": "reps.csv", "what": "replicates",
                                                  "columns": ["Sample", {"gene": "target"}, "ct_mean|round:1"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "reps.csv")
    assert list(out.columns) == ["Sample", "gene", "ct_mean"] and set(out.gene) == {"Ref", "X"}
    txt, err = T.execute(ws, "qpcr_write_table", {"filename": "r2.csv", "what": "replicates",
                                                  "columns": {"s": "sample", "t": "target"}})
    assert not err and list(pd.read_csv(ws.out_dir / "r2.csv").columns) == ["s", "t"]
    txt, err = T.execute(ws, "qpcr_write_table", {"filename": "r3.csv", "what": "replicates", "columns": ["nope"]})
    assert err and "unknown fields" in txt


# ------------------------------------------------------------------ 4. bare xPONENT exports, multiplex tables
def _strip_expected(path):
    out, skip = [], False
    for line in path.read_text().splitlines():
        if line.startswith('"DataType:"'):
            skip = "Expected" in line
        if not skip:
            out.append(line)
    path.write_text("\n".join(out) + "\n")


def test_bare_xponent_names_say_which_standards_need_concentrations(tmp_path):
    d = tmp_path / "d"
    t = make_mx_plate(d, seed=1, fmt="xponent")
    _strip_expected(d / t["file"])
    s = M.MultiplexSession(ArtifactStore(tmp_path / "o"), resolve=lambda n: d / n)
    s.figures = False
    res = s.load([t["file"]])["plates"][0]
    df = s.plates[res["plate"]].df
    assert set(df[df.kind == "standard"]["sample"]) == {f"Standard{i}" for i in range(1, 8)}
    assert set(df[df.kind == "control"]["sample"]) == {"Control1"} and (df[df.kind == "blank"]["well"].nunique() == 2)
    need = res["standards_without_conc"]
    assert need["labels"][0] == "Standard1" and need["labels"][-1] == "Standard7" and need["analytes"] == "all"
    f = next(f for f in s.findings if f.code == "multiplex.no_standards")
    assert f.severity == "block" and "Standard1" in f.message and "Standard7" in f.message


def test_multiplex_write_table_first_well_and_standard_names(tmp_path):
    d = tmp_path / "d"
    t = make_mx_plate(d, seed=1, fmt="xponent")
    ws = T.Workspace(d, tmp_path / "run")
    assert not T.execute(ws, "multiplex_load", {"files": [t["file"]]})[1]
    assert not T.execute(ws, "multiplex_analyze", {})[1]
    txt, err = T.execute(ws, "multiplex_write_table", {
        "filename": "s.csv", "what": "long", "controls": True,
        "columns": ["Analyte", "sample", {"first": "wells|first"}, "well", {"conc": "conc|round:2"}, "status"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "s.csv")
    assert list(out.columns) == ["Analyte", "sample", "first", "well", "conc", "status"]
    assert (out["first"] == out["well"]).all() and not out["well"].astype(str).str.contains(";").any()
    txt, err = T.execute(ws, "multiplex_write_table", {
        "filename": "std.csv", "what": "standards",
        "columns": ["analyte", "standard", "conc_nominal", "back_calc", "recovery_pct"]})
    assert not err, txt
    std = pd.read_csv(ws.out_dir / "std.csv")
    assert std["standard"].astype(str).str.startswith("Standard").all() and std["conc_nominal"].max() > 0


# ------------------------------------------------------------------ 5. ELISA: an extrapolated top
def _elisa(tmp, c_mult, top_od=3.0):
    """Standards 2-fold from 1000 down; the curve's midpoint at c_mult x the top standard."""
    rng = np.random.default_rng(0)
    stds = {f"STD{i + 1}": 1000 / 2 ** i for i in range(7)}
    a, b, c, dd = 0.05, 1.0, 1000 * c_mult, top_od
    od, layout = {}, {}
    wells = iter(f"{r}{k}" for k in range(1, 13) for r in "ABCDEFGH")
    for lab, x in stds.items():
        for _ in range(2):
            w = next(wells)
            layout[w], od[w] = lab, float(four_pl(np.array([x]), a, b, c, dd)[0] * rng.lognormal(0, 0.02))
    for k, x in enumerate((30.0, 200.0, 700.0)):
        for _ in range(2):
            w = next(wells)
            layout[w], od[w] = f"S{k + 1}", float(four_pl(np.array([x]), a, b, c, dd)[0])
    p = ElisaPlate(ArtifactStore(tmp), "p", od, layout, stds)
    return p, p.analyze()


def test_elisa_flags_an_extrapolated_top(tmp_path):
    p, res = _elisa(tmp_path / "a", c_mult=8.0, top_od=14.0)          # standards on the lower shoulder only
    f = next(f for f in p.findings if f.code == "elisa.top_extrapolated")
    assert f.evidence["upper_asymptote"] > 1.5 * f.evidence["max_standard_od"]
    assert f.evidence["ec50"] > f.evidence["top_standard"]
    assert f.evidence["change_pct_with_bounded_top"]                   # the bounded-top sensitivity refit ran
    assert res["quantified"]
    p2, _ = _elisa(tmp_path / "b", c_mult=0.15)                        # a full sigmoid within the standards
    assert not any(f.code == "elisa.top_extrapolated" for f in p2.findings)


def test_dose_table_replays_and_names_its_method(tmp_path):
    truth = {(c, t, y): (10.0, 2.0) for c in ("LineA", "LineB") for t in (24, 48) for y in (False, True)}
    d = tmp_path / "d"
    d.mkdir()
    _workbook(d / "s1.xlsx", truth)
    s = _session(d, tmp_path)
    plates = [p["plate"] for p in s.load_dose_table("s1.xlsx", sheet="Viability")["plates"]]
    for p in plates:
        s.dose_response(p)
    r = pr.replay(s.recipe(), d, ArtifactStore(tmp_path / "replay"))
    ic = lambda ses: {p: next(iter(ses.dose[p].values()))["ic50"] for p in plates}  # noqa: E731
    assert len(ic(r)) == 8 and ic(r) == ic(s)
    assert "doses in rows" in pr.methods_text(s.recipe())
