"""Multiplex immunoassays (benchanalyst/assays/multiplex.py, tools_multiplex.py, figures_multiplex.py) against synthetic
plates with known truth and planted problems (benchanalyst/synth_multiplex.py): a hook effect (IL-1b), a low-bead
region (IL-10), swapped standards on one analyte (IFN-g), a high blank (IL-8), one low-bead well (TNF-a, S07), and an
analyte with every sample below the range (IL-17A)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_multiplex  # noqa: F401  (registers the multiplex_ tools)
from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import multiplex as M
from benchanalyst.synth_multiplex import ANALYTES, curve, make_legendplex, make_plate, simulate, write_long
from conftest import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ("IL-6", "TNF-a", "IL-2")          # analytes with no planted problem and samples in range


def _codes(s):
    return {(f.code, tuple(f.samples)) for f in s.findings}


def _session(d, tmp):
    return M.MultiplexSession(ArtifactStore(tmp), resolve=lambda n: d / n)


@pytest.fixture(scope="module")
def xp(tmp_path_factory):
    d = tmp_path_factory.mktemp("mx") / "xponent"
    truth = make_plate(d, seed=1, fmt="xponent")
    s = _session(d, tmp_path_factory.mktemp("mxrun"))
    s.figures = False
    s.load([truth["file"]])
    s.analyze()
    return s, truth, d


# ------------------------------------------------------------------ readers
def test_read_xponent_blocks(xp):
    s, truth, d = xp
    p = next(iter(s.plates.values()))
    df = p.df
    assert p.fmt == "xponent" and p.analytes == list(ANALYTES)
    assert df["well"].nunique() == 66 and len(df) == 66 * 8
    assert set(df[df.kind == "blank"]["well"]) == {"A1", "B1"}
    assert df[df.kind == "standard"]["sample"].nunique() == 7 and df[df.kind == "sample"]["sample"].nunique() == 24
    assert (df[df.kind == "control"]["sample"] == "Control1").all()
    il6 = df[(df.analyte == "IL-6") & (df["sample"] == "Standard1")]
    assert (il6["expected"] == 10000).all()
    assert (df[df.kind == "sample"]["dilution"] == 2).all()                 # the file's Dilution Factor block
    assert p.units["IL-6"] == "pg/mL" and df["count"].notna().all()


def test_read_xponent_with_per_well_expected_and_result_block(tmp_path):
    """The other layouts real files use: the expected concentrations as a Location/Sample block, and xPONENT's own
    Result (concentration) block, kept as the vendor's answer."""
    lines = ['"Program","xPONENT",,"LX200"', '', '"Results"', '', '"DataType:","Median"',
             '"Location","Sample","IL-6","IL-8","Total Events"']
    std = {"Standard1": 1000, "Standard2": 250, "Standard3": 62.5, "Standard4": 15.6, "Standard5": 3.9}
    p = dict(d=20000, c=300, b=1.0, g=1.0)
    wells = []
    for i, (lab, x) in enumerate([("Background0", 0)] + list(std.items()) + [("Unknown1", 40)]):
        w = f"{'ABCDEFGH'[i]}1"
        wells.append((i + 1, w, lab, x))
        lines.append(f'"{i + 1}(1,{w})","{lab}","{20 + curve(x, p):.1f}","{25 + curve(x, p) / 2:.1f}","900"')
    lines += ['', '"DataType:","Count"', '"Location","Sample","IL-6","IL-8","Total Events"']
    lines += [f'"{n}(1,{w})","{lab}","80","77","900"' for n, w, lab, _ in wells]
    lines += ['', '"DataType:","Result"', '"Location","Sample","IL-6","IL-8"']
    lines += [f'"{n}(1,{w})","{lab}","{x:g}","OOR <"' for n, w, lab, x in wells]
    lines += ['', '"DataType:","Standard Expected Concentration"', '"Location","Sample","IL-6","IL-8"']
    lines += [f'"{n}(1,{w})","{lab}","{x:g}","{x:g}"' for n, w, lab, x in wells if lab.startswith("Standard")]
    (tmp_path / "run.csv").write_text("\n".join(lines) + "\n")
    p0 = M.read_any(tmp_path / "run.csv")[0]
    assert p0.fmt == "xponent" and p0.analytes == ["IL-6", "IL-8"]
    df = p0.df
    assert df[(df["sample"] == "Standard3") & (df.analyte == "IL-8")]["expected"].iloc[0] == 62.5
    assert df[(df["sample"] == "Unknown1") & (df.analyte == "IL-6")]["vendor_conc"].iloc[0] == 40
    assert np.isnan(df[(df["sample"] == "Unknown1") & (df.analyte == "IL-8")]["vendor_conc"].iloc[0])  # 'OOR <'
    assert (df["count"] == 80).sum() == 7


def test_read_bioplex_msd_long_and_the_same_answer(tmp_path, xp):
    s0, truth, _ = xp
    ref = {(r["sample"], a): r["conc"] for a, o in next(iter(s0.results.values())).items() for r in o["samples"]
           if r["status"] == "ok"}
    for fmt in ("bioplex", "msd", "long"):
        d = tmp_path / fmt
        t = make_plate(d, seed=1, fmt=fmt)
        s = _session(d, tmp_path / f"run_{fmt}")
        s.figures = False
        s.load([t["file"]], dilution=2)
        p = next(iter(s.plates.values()))
        assert p.fmt == fmt and [M.norm_analyte(a) for a in p.analytes] == [M.norm_analyte(a) for a in ANALYTES]
        assert set(p.df[p.df.kind == "blank"]["well"]) == {"A1", "B1"}
        assert p.df[p.df.kind == "standard"]["sample"].nunique() == 7
        assert p.has_counts() == (fmt != "msd")
        s.analyze()
        got = {(r["sample"], a): r["conc"] for a, o in next(iter(s.results.values())).items() for r in o["samples"]
               if r["status"] == "ok"}
        # MSD signals are the same numbers x 40 (a scale factor): the concentrations do not change
        common = set(ref) & set(got)
        assert len(common) >= 120, fmt
        assert max(abs(got[k] / ref[k] - 1) for k in common) < 0.02, fmt
        assert ("multiplex.no_bead_counts", ()) not in _codes(s)        # MSD has no beads: nothing to say


def test_read_legendplex_classifies_beads(tmp_path):
    d = tmp_path / "lp"
    truth = make_legendplex(d, seed=3, plant=("low_beads",), n_samples=6)
    files = sorted(p.name for p in d.glob("*.fcs"))
    p = M.read_legendplex([d / f for f in files], truth["panel"], layout=M._read_layout(d / "layout.csv"))[0]
    df = p.df
    assert p.meta["channels"] == {"fsc": "FSC-A", "ssc": "SSC-A", "classify": "APC-A", "reporter": "PE-A"}
    ratios = [r["mfi"] / truth["medians"][r["well"]][r["analyte"]] for _, r in df.iterrows()]
    assert np.median(np.abs(np.array(ratios) - 1)) < 0.03 and max(abs(x - 1) for x in ratios) < 0.25
    il10 = df[df.analyte == "IL-10"]["count"]
    other = df[df.analyte == "IL-6"]["count"]
    assert il10.median() < 40 and other.median() > 200          # the under-loaded bead region is seen as such
    assert set(df["sample"]) >= {"C7", "C0", "S01"}             # layout.csv maps files to samples


def test_detection_of_each_format(tmp_path, xp):
    from benchanalyst.detect import detect_folder
    _, _, d = xp
    r = detect_folder(d)
    assert r["assay"] == "multiplex" and r["confidence"] == "high"
    assert r["analytes"] == list(ANALYTES) and "S01" in r["samples"] and "Standard1" not in r["samples"]
    assert "Analytes:" in r["draft_sheet"] and "<LLOQ" in r["draft_sheet"]
    for fmt in ("bioplex", "msd", "long"):
        dd = tmp_path / fmt
        make_plate(dd, seed=2, fmt=fmt)
        assert detect_folder(dd)["assay"] == "multiplex", fmt
    lp = tmp_path / "lp"
    make_legendplex(lp, seed=1, n_samples=2)
    r = detect_folder(lp)
    assert r["assay"] == "multiplex" and r["format"] == "legendplex" and r["samples"][:2] == ["C7", "C6"]
    assert "Panel (bead ID" in r["draft_sheet"]
    (lp / "experiment.md").write_text("# Blood\n\nFlow cytometry, FCS files.\n")   # the same FCS without the words
    assert detect_folder(lp)["assay"] == "flow"


# ------------------------------------------------------------------ fits
def test_fit_model_rule():
    x = np.repeat([1, 4, 16, 64, 256, 1024, 4096, 16384.0], 2)
    p5 = dict(d=20000, c=900, b=1.2, g=0.35)
    y5 = curve(x, p5) * (1 + 0.01 * np.tile([1, -1], 8))
    f = M.fit_curve(x, y5, "auto")
    assert f["model"] == "5pl" and "F test" in f["rule"] and f["f_p"] < 0.05
    y4 = curve(x, dict(d=20000, c=900, b=1.1, g=1.0)) * (1 + 0.02 * np.tile([1, -1], 8))
    f = M.fit_curve(x, y4, "auto")
    assert f["model"] == "4pl" and "does not fit significantly better" in f["rule"]
    assert M.fit_curve(x, y5, "4pl")["model"] == "4pl" and "chosen by the user" in M.fit_curve(x, y5, "4pl")["rule"]
    f = M.fit_curve(x[:10], y4[:10], "auto")                    # 5 levels: the 5PL is not tried
    assert f["model"] == "4pl" and "needs >= 6" in f["rule"]
    with pytest.raises(M.MultiplexError):
        M.fit_curve(x[:6], y4[:6])


def test_inverse_never_extrapolates():
    p = (10.0, 1.0, 100.0, 1000.0)
    assert np.isnan(M.curve_inv("4pl", p, 5.0)) and np.isnan(M.curve_inv("4pl", p, 1001.0))
    x = float(M.curve_inv("4pl", p, float(M.curve_f("4pl", p, 50.0))))
    assert abs(x - 50) < 1e-6


# ------------------------------------------------------------------ range and status
def test_range_status_and_accuracy(xp):
    s, truth, _ = xp
    res = next(iter(s.results.values()))
    for a in CLEAN:
        o = res[a]
        assert o["status"] == "quantified" and o["lloq"] < o["uloq"]
        lv = [r for r in o["levels"] if r["in_range"]]
        assert all(70 <= r["recovery_pct"] <= 130 and (r["conc_cv_pct"] or 0) <= 20 for r in lv)
        q = []
        for r in o["samples"]:
            if r["kind"] != "sample":
                continue
            sid = f"{o['id']}/{r['sample']}"
            if r["status"] == "ok":
                assert o["mfi_lloq"] <= r["net_mfi"] <= o["mfi_uloq"]
                x = float(M.curve_inv(o["model"], o["params"], r["net_mfi"]))
                assert abs(r["conc"] - 2 * x) < 1e-4 * r["conc"]   # x dilution, from the curve (net_mfi is rounded)
                assert s.store.get(sid + "/conc").value == pytest.approx(r["conc"])
                q.append(r["conc"] / truth["samples"][r["sample"]]["conc"][a])
            else:
                assert r["status"] in ("<LLOQ", ">ULOQ") and s.store.get(sid + "/conc") is None
                assert r["conc_text"][0] in "<>"
        q = np.array(q)
        assert len(q) >= 20 and np.mean(np.abs(q - 1) <= 0.2) >= 0.9, a
    # below the range: text, never a number (IL-17A: every sample)
    o = res["IL-17A"]
    assert o["counts"]["<LLOQ"] == 24 and not any(r["conc"] for r in o["samples"] if r["kind"] == "sample")
    assert s.store.get("mplex/IL-17A/S01/status").value == "<LLOQ" and s.store.get("mplex/IL-17A/S01/conc") is None
    assert s.store.get("mplex/IL-6/S20/conc").value == pytest.approx(
        next(r["conc"] for r in res["IL-6"]["samples"] if r["sample"] == "S20"))


# ------------------------------------------------------------------ findings
def test_planted_findings(xp):
    s, _, _ = xp
    c = _codes(s)
    res = next(iter(s.results.values()))
    assert ("multiplex.low_bead_count", ("IL-10",)) in c and ("multiplex.low_bead_count", ("TNF-a",)) in c
    f = next(f for f in s.findings if f.code == "multiplex.low_bead_count" and f.samples == ["IL-10"])
    assert "most wells" in f.message and "multiplex.min_beads" in f.message and "35-50" in f.message
    f = next(f for f in s.findings if f.code == "multiplex.low_bead_count" and f.samples == ["TNF-a"])
    assert f.evidence["wells"] == ["G4"]
    # swapped standards refuse that analyte, not the plate
    assert ("multiplex.standards_not_monotonic", ("IFN-g",)) in c
    assert res["IFN-g"]["status"] == "refused" and all(r["status"] == "not quantified" for r in res["IFN-g"]["samples"])
    assert not s.store.search("mplex/IFN-g/", contains="/conc")
    assert sum(o["status"] == "quantified" for o in res.values()) == 7
    # hook effect: the top standard left out, the range ends below it
    assert ("multiplex.hook_effect", ("IL-1b",)) in c
    assert res["IL-1b"]["levels"][-1]["hook"] and res["IL-1b"]["uloq"] <= 2500
    assert ("multiplex.high_blank", ("IL-8",)) in c
    assert ("multiplex.most_out_of_range", ("IL-17A",)) in c
    # no false alarms on the clean analytes
    for a in CLEAN:
        assert not any(f.samples == [a] and f.code in ("multiplex.hook_effect", "multiplex.high_blank",
                                                        "multiplex.standards_not_monotonic") for f in s.findings), a


def test_min_beads_is_a_setting(tmp_path):
    d = tmp_path / "d"
    t = make_plate(d, seed=1, fmt="long", plant=("low_beads",))
    s = _session(d, tmp_path / "r")
    s.figures = False
    s.load([t["file"]], min_beads=10)
    assert ("multiplex.low_bead_count", ("IL-10",)) not in _codes(s)
    s2 = _session(d, tmp_path / "r2")
    s2.load([t["file"]])
    assert ("multiplex.low_bead_count", ("IL-10",)) in _codes(s2)
    from benchanalyst.settings import BY_KEY, apply_pins
    assert BY_KEY["multiplex.min_beads"].default == 50
    args, notes = apply_pins("multiplex_load", {"files": ["x"]}, {"multiplex.min_beads": 35})
    assert args["min_beads"] == 35 and notes


def test_replicate_cv_unusable_curve_names_and_plates(tmp_path):
    df, truth = simulate(seed=4, plant=())
    # one sample's replicate wells far apart
    i = df.index[(df["sample"] == "S05") & (df.analyte == "IL-6")][0]
    df.loc[i, "mfi"] = df.loc[i, "mfi"] * 3
    # IL-2's standards all at one signal: no curve
    df.loc[(df.analyte == "IL-2") & (df.kind == "standard"), "mfi"] = 500.0
    d = tmp_path / "d"
    d.mkdir()
    write_long(d / "p1.csv", df, plate="p1")
    # a second plate reading 2.5x brighter, sharing the sample names (bridging samples)
    df2 = df.copy()
    df2["mfi"] = df2["mfi"] * 2.5
    df2.loc[(df2.analyte == "IL-6") & (df2.kind == "sample"), "mfi"] *= 1.8
    write_long(d / "p2.csv", df2, plate="p2")
    s = _session(d, tmp_path / "r")
    s.figures = False
    s.load(["p1.csv"], name="p1", analytes=["IL-6", "TNF-alpha", "IL-12p70", "IL-10", "IL-1b", "IFN-gamma", "IL-8",
                                             "IL-2", "IL-17A"])
    s.load(["p2.csv"], name="p2")
    s.analyze()
    c = _codes(s)
    assert ("multiplex.high_replicate_cv", ("IL-6",)) in c
    f = next(f for f in s.findings if f.code == "multiplex.high_replicate_cv")
    assert "S05" in f.evidence["samples"]
    assert ("multiplex.curve_unusable", ("IL-2",)) in c or ("multiplex.standards_not_monotonic", ("IL-2",)) in c
    f = next(f for f in s.findings if f.code == "multiplex.analyte_name_mismatch")
    assert f.severity == "warn" and f.evidence["sheet_only"] == ["IL-12p70"]   # TNF-alpha = TNF-a, IFN-gamma = IFN-g
    pd_ = [f for f in s.findings if f.code == "multiplex.plate_difference"]
    assert pd_ and any(f.samples == ["IL-6"] and "bridge" in f.evidence for f in pd_)
    assert any("apart in MFI" in f.message for f in pd_)
    # a sample measured on two plates has no plate-free number (which plate would it be?)
    assert s.store.get("mplex/IL-6/S05/conc") is None and "several plates" in s.store.get("mplex/IL-6/S05/status").value


def test_noise_floor_and_dilution_series(tmp_path):
    """Two things real exports showed (eval/PUBLIC-VALIDATION.md, multiplex): the lowest standards of a long series sit
    at the background and wander by noise, which is not a swap (CDC plates); and a sample run as a dilution series
    has one row per dilution, its wells are not replicates (a Bio-Plex export)."""
    df, _ = simulate(seed=4, plant=())
    lo = (df.analyte == "IL-2") & (df.kind == "standard")
    df.loc[lo & (df["sample"] == "Standard7"), "mfi"] = 34.0         # lowest standard above the next: noise at the floor
    df.loc[lo & (df["sample"] == "Standard6"), "mfi"] = 19.0
    s01 = df.index[(df["sample"] == "S01")]
    wells = sorted(df.loc[s01, "well"].unique())
    df.loc[s01[df.loc[s01, "well"] == wells[1]], "dilution"] = 8.0
    d = tmp_path / "d"
    d.mkdir()
    write_long(d / "p.csv", df)
    s = _session(d, tmp_path / "r")
    s.figures = False
    s.load(["p.csv"])
    s.analyze()
    res = next(iter(s.results.values()))
    assert res["IL-2"]["status"] == "quantified", res["IL-2"]["reason"]
    assert not any(f.code == "multiplex.standards_not_monotonic" and f.samples == ["IL-2"] for f in s.findings)
    names = [r["sample"] for r in res["IL-6"]["samples"]]
    assert "S01 (1:2)" in names and "S01 (1:8)" in names and "S01" not in names
    row = next(r for r in res["IL-6"]["samples"] if r["sample"] == "S01 (1:8)")
    assert row["dilution"] == 8 and len(row["wells"].split(";")) == 1


def test_extrapolation_guard_and_sheet_names(xp, tmp_path):
    s, truth, d = xp
    ws = T.Workspace(d, tmp_path / "ws")
    ws.sheet_text = "Analytes: IL-6, TNF-a, IL-99\n"
    s2 = M.MultiplexSession(ws.store, resolve=lambda n: d / n)
    s2.figures = False
    s2.load([truth["file"]])
    s2.analyze()
    ws.assays["multiplex"] = s2
    o = s2.results[next(iter(s2.results))]["IL-17A"]
    s2.store.number(f"{o['id']}/S01/conc", 1.0, "pg/mL")       # a number for a sample below the range
    got = s2.verify(ws)
    assert any(f.code == "multiplex.extrapolated" and f.severity == "block" for f in got)
    f = next(f for f in got if f.code == "multiplex.analyte_name_mismatch")
    assert "IL-99" in f.message


# ------------------------------------------------------------------ tools, review, replay
def _ws(d, tmp, sheet=""):
    ws = T.Workspace(d, tmp)
    ws.sheet_text = sheet
    return ws


def test_tools_tables_groups_and_review(tmp_path):
    d = tmp_path / "d"
    t = make_plate(d, seed=1, fmt="xponent")
    ws = _ws(d, tmp_path / "run", (d / "experiment.md").read_text())
    txt, err = T.execute(ws, "multiplex_load", {"analytes": list(ANALYTES)})
    assert not err, txt
    res = json.loads(txt)
    assert res["plates"][0]["analytes"] == list(ANALYTES)
    txt, err = T.execute(ws, "multiplex_analyze", {})
    assert not err, txt
    res = json.loads(txt)
    keys = {f["key"] for f in res["findings"]}
    assert "multiplex.standards_not_monotonic:IFN-g" in keys and "multiplex.hook_effect:IL-1b" in keys
    txt, err = T.execute(ws, "multiplex_write_table", {"filename": "cytokines.csv", "what": "long",
                                                       "columns": ["sample", "analyte", {"concentration": "conc"},
                                                                   "status"]})
    assert not err, txt
    out = pd.read_csv(ws.out_dir / "cytokines.csv")
    assert list(out.columns) == ["sample", "analyte", "concentration", "status"] and len(out) == 24 * 8
    assert out[out.status != "ok"]["concentration"].isna().all()
    T.execute(ws, "multiplex_write_table", {"filename": "wide.csv", "what": "wide"})
    wide = pd.read_csv(ws.out_dir / "wide.csv")
    assert len(wide) == 24 and list(wide.columns)[:2] == ["sample", "IL-6"]
    assert wide["IL-17A"].astype(str).str.startswith("<").all()
    conds = {s_: {"group": v["group"]} for s_, v in t["samples"].items()}
    T.execute(ws, "record_conditions", {"conditions": conds})
    txt, err = T.execute(ws, "multiplex_compare_groups", {"group_field": "group", "design": "two_group",
                                                          "order": ["control", "LPS"]})
    assert not err, txt
    res = json.loads(txt)
    tested = {r["analyte"]: r for r in res["tested"]}
    skipped = {r["analyte"]: r["why"] for r in res["skipped"]}
    assert "IL-6" in tested and tested["IL-6"]["p"] < 0.001 and ws.store.get("stats/mplex_IL-6/p") is not None
    assert "IFN-g" in skipped and "IL-17A" in skipped and "outside the quantifiable range" in skipped["IL-17A"]
    # the review: exclude the low-bead analyte; its numbers and findings go
    requests = []
    ws.review_handler = lambda r: (requests.append(r), {"decision": "adjust", "exclude_analytes": ["IL-10"],
                                                        "models": {"IL-6": "5pl"}})[1]
    txt, err = T.execute(ws, "review_multiplex", {"note": "IL-10 has few beads."})
    assert not err, txt
    req = requests[0]
    assert req["kind"] == "multiplex" and len(req["analytes"]) == 8
    card = next(c for c in req["analytes"] if c["analyte"] == "IL-1b")
    assert "hook effect" in card["flags"] and card["curve"] and any(p["hook"] for p in card["points"])
    assert next(c for c in req["analytes"] if c["analyte"] == "IFN-g")["status"] == "refused"
    res = json.loads(txt)
    assert res["applied"][0]["exclude"] == ["IL-10"]
    assert ws.store.get("mplex/IL-10/S01/conc") is None and ws.store.get("mplex/IL-10/S01/status").value == "excluded"
    assert ws.store.get("mplex/Plate1_xponent/IL-6/fit/model").value == "5pl"
    assert not any(f.code.startswith("multiplex.") and f.samples == ["IL-10"] for f in ws.findings.items)
    assert json.loads((ws.out_dir / "reviews.json").read_text())[-1]["applied"][0]["kind"] == "multiplex_analytes"


def test_replay_reproduces_numbers(xp, tmp_path):
    s, _, d = xp
    r = M.replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in r.store.items.items() if v.kind == "number"}
    assert a and set(a) == set(b)
    assert all(a[k] == b[k] or (np.isnan(a[k]) and np.isnan(b[k])) for k in a)


# ------------------------------------------------------------------ the agent, end to end
def _acks(key):
    def step(messages):
        try:
            res = json.loads(messages[-1]["content"])
        except (json.JSONDecodeError, AttributeError):
            res = {}
        fs = [f for f in res.get(key) or res.get("findings") or [] if isinstance(f, dict)
              and f.get("severity") in ("warn", "block") and not f.get("acknowledged")]
        return [("acknowledge", {"items": [{"key": f["key"], "handling": "named in the report with the analyte"}
                                           for f in fs]})] if fs else [("list_artifacts", {"prefix": "mplex/IL-6/"})]
    return step


REPORT = ("## Multiplex\n\nEight cytokines on one Luminex plate. IL-6 in S20 was [[mplex/IL-6/S20/conc]] pg/mL "
          "(range [[mplex/Plate1_xponent/IL-6/lloq]]-[[mplex/Plate1_xponent/IL-6/uloq]] in the well, model "
          "[[mplex/Plate1_xponent/IL-6/fit/model]]); LPS vs control p = [[stats/mplex_IL-6/p]].\n\n"
          "## Data quality\n\n- IL-10: low bead count in most wells (median [[mplex/Plate1_xponent/IL-10/median_beads]] "
          "beads per region), reported with a caveat.\n- TNF-a: one well (G4) below the bead count threshold.\n"
          "- IFN-g: standards out of order, possibly swapped; not quantified.\n- IL-1b: hook effect at the top "
          "standard, which was left out.\n- IL-8: high blank.\n- IL-17A: every sample below the LLOQ "
          "([[mplex/IL-17A/S01/status]]).\n")


def _steps(review=False):
    return [
        [("read_file", {"name": "experiment.md"})],
        [("multiplex_load", {"analytes": list(ANALYTES)})],
        [("multiplex_analyze", {})],
        *([[("review_multiplex", {"note": "IL-10 has few beads"})]] if review else []),
        [("record_conditions", {"conditions": {f"S{i:02d}": {"group": "control" if i <= 12 else "LPS"}
                                               for i in range(1, 25)}})],
        [("multiplex_compare_groups", {"group_field": "group", "design": "two_group", "order": ["control", "LPS"]})],
        [("multiplex_write_table", {"filename": "cytokines.csv", "what": "long",
                                    "columns": ["sample", "analyte", "conc", "status"]})],
        [("verify", {})], _acks("open_findings"), _acks("remaining"),
        [("finish", {"report": REPORT})],
    ]


def test_agent_run_end_to_end_with_methods_figures_and_reproduce(tmp_path):
    from benchanalyst import figures
    from benchanalyst.methods import methods_markdown
    d = tmp_path / "data"
    make_plate(d, seed=1, fmt="xponent")
    run = tmp_path / "run"
    client = ScriptedClient(_steps())
    meta = agent.analyze(d, run, AgentConfig(max_turns=30), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    system = client.seen[0][0]["content"]
    assert "multiplex_load" in system and "The data folder holds a multiplex immunoassay" in system
    rep = (run / "report.md").read_text()
    assert "IFN-g" in rep and "multiplex.low_bead_count" in rep
    txt = methods_markdown(run)
    assert "Multiplex immunoassays" in txt and "F test" in txt and "70-130% recovery" in txt
    assert "never extrapolated" in txt and "Gottschalk" in txt and "fewer than 50 beads" in txt
    got = figures.build(run)
    ids = {p["id"] for p in got["panels"]}
    assert {"mplex_curves_Plate1_xponent", "mplex_heatmap", "mplex_IL-6"} <= ids
    assert "mplex_IFN-g" not in ids                                     # refused: no numbers, no group plot
    curves = next(p for p in got["panels"] if p["id"] == "mplex_curves_Plate1_xponent")
    assert "Not quantified: IFN-g" in curves["legend"] and (run / curves["files"]["svg"]).exists()
    heat = next(p for p in got["panels"] if p["id"] == "mplex_heatmap")
    assert "below the LLOQ" in heat["legend"] and "Hatched" in heat["legend"]
    il6 = next(p for p in got["panels"] if p["id"] == "mplex_IL-6")
    assert il6["kind"] == "results"
    # the step card's picture is drawn even after the final figures changed matplotlib's global settings (a server
    # process does both; it raised a mathtext ParseException there)
    again = M.replay(run / "recipe.json", d, ArtifactStore(tmp_path / "again"), figures=True)
    assert again.store.get("mplex/Plate1_xponent/fig/curves") is not None
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, str(run / "reproduce.py"), str(d), str(tmp_path / "rep")],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((run / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("mplex/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("mplex/")}
    assert len(a) > 300 and a == b


def test_interactive_review_then_adjust_a_finished_run(tmp_path):
    from benchanalyst import revise
    d = tmp_path / "data"
    make_plate(d, seed=1, fmt="xponent")
    run = tmp_path / "run"
    ws_ref = {}

    def handler(req):
        ws_ref["req"] = req
        return {"decision": "adjust", "exclude_analytes": ["IL-10"]}
    cfg = AgentConfig(max_turns=30, interactive=True)
    meta = agent.analyze(d, run, cfg, client=ScriptedClient(_steps(review=True)), review_handler=handler)
    assert meta["finished"], meta
    assert ws_ref["req"]["kind"] == "multiplex"
    arts = {x["id"]: x for x in json.loads((run / "artifacts.json").read_text())}
    assert arts["mplex/IL-10/S01/status"]["value"] == "excluded" and "mplex/IL-10/S01/conc" not in arts
    # Adjust on the finished run: the card is rebuilt without the model, with the earlier decision kept
    got = revise.review_data_for_run(run, tmp_path / "adj")
    card = next(r for r in got["reviews"] if r["kind"] == "multiplex")
    assert next(c for c in card["analytes"] if c["analyte"] == "IL-10")["status"] == "excluded"
    changes = revise.changes_from_review("multiplex", {"exclude_analytes": ["IL-17A"], "include_analytes": ["IL-10"]})
    assert changes == [{"kind": "multiplex_analytes", "exclude": ["IL-17A"], "include": ["IL-10"], "models": {}}]
    out = tmp_path / "v2"
    m2 = revise.regate(run, out, changes)
    assert m2["finished"], m2
    arts = {x["id"]: x for x in json.loads((out / "artifacts.json").read_text())}
    assert arts["mplex/IL-17A/S01/status"]["value"] == "excluded" and "mplex/IL-10/S13/conc" in arts
    assert "analytes excluded: IL-17A" in (out / "report.md").read_text()


def test_prompt_note_only_for_multiplex_folders(tmp_path, xp):
    _, _, d = xp
    assert agent.multiplex_note(d)
    other = tmp_path / "flow"
    other.mkdir()
    (other / "experiment.md").write_text("# T cells\n")
    assert not agent.multiplex_note(other)


def test_start_sheet_questions(xp):
    from benchanalyst.detect import detect_folder
    from benchanalyst.start_sheet import files_line, guess_groups, suggestions
    _, _, d = xp
    det = detect_folder(d)
    groups = guess_groups(det, d, (d / "experiment.md").read_text())
    assert groups and [g["name"] for g in groups["groups"]] == ["control", "LPS"]
    qs = suggestions(det, groups)
    assert 3 <= len(qs) <= 4 and "differ between control and LPS" in qs[0] and qs[-1].startswith("Just report")
    assert any("quantified" in q for q in qs)
    line = files_line(det, groups)
    assert "1 multiplex file" in line and "Multiplex immunoassay" in line and "2 groups" in line
