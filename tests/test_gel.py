"""DNA gels (assays/gel.py, tools_gel.py): ladder matching, the fit, sizing accuracy and genotype calls on synthetic gels
with known truth (synth_gel.py), every finding, detection, a scripted agent run with replay, and review corrections."""

import json

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_gel  # noqa: F401  (registers the gel_ tools)
from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import gel as gm
from benchanalyst.assays.gel import GelError, GelSession, find_images, methods_text, replay
from benchanalyst.synth_gel import LADDER_NAMES, make_gel, row_of, truth_path
from conftest import ScriptedClient

ALLELES = {"WT": [300], "KO": [450]}


def _controls(t):
    out = {}
    for k, ln in enumerate(t["lanes"], 1):
        if ln["role"] == "ntc":
            out[str(k)] = "NTC"
        elif ln["role"] == "control":
            out[str(k)] = ln["expected"]
    return out


def _run(d, tmp, t, figures=False, genotype=True, **gkw):
    s = GelSession(ArtifactStore(tmp))
    s.figures = figures
    s.load(find_images(d))
    s.detect_lanes("gel1", n_lanes=len(t["lanes"]), lane_labels=[ln["label"] for ln in t["lanes"]])
    lad = [k for k, ln in enumerate(t["lanes"], 1) if ln["role"] == "ladder"]
    s.ladder("gel1", lad, LADDER_NAMES[t["ladder"]])
    s.detect_bands("gel1")
    if genotype and t["kind"] == "genotyping":
        s.genotype("gel1", ALLELES, controls=_controls(t), **gkw)
    return s


def _codes(s):
    return {f.code for f in s.verify()}


def _size_errors(s, t):
    """% error of every product band sized in range, against the band of known size nearest in row."""
    truth = {}
    for b in t["bands"]:
        truth.setdefault(b["lane"], []).append(b)
    errs = []
    for k, lv in s.bands["gel1"]["lanes"].items():
        for b in lv["bands"]:
            if b["status"] != "ok" or "primer_dimer" in b["flags"]:
                continue
            tb = min(truth[k], key=lambda x: abs(x["row"] - b["row"]))
            errs.append((100 * (b["size_bp"] / tb["size_bp"] - 1), 100 * b["size_unc_bp"] / b["size_bp"]))
    return errs


# ------------------------------------------------------------------ ladders
def test_ladder_table_resolution_and_sources():
    lads = gm.ladders()
    for lid, lad in lads.items():
        assert lad["source_url"], lid
        if lad["verified"]:
            assert lad["sizes_bp"] == sorted(lad["sizes_bp"], reverse=True) and len(lad["sizes_bp"]) >= 10, lid
        elif lad["sizes_bp"]:                            # the vendor's list entered from knowledge: says so
            assert lad["sizes_bp"] == sorted(lad["sizes_bp"], reverse=True) and len(lad["sizes_bp"]) >= 5, lid
            assert lad["provenance"].startswith("recalled"), lid
        else:
            assert lad["sizes_bp"] == [], lid
    kinds = {lad["kind"] for lad in lads.values() if lad["verified"]}
    assert {"1kb", "1kb_plus", "100bp", "50bp"} <= kinds
    cases = {"GeneRuler 1 kb Plus DNA Ladder (Thermo Scientific, SM1331)": "thermo_generuler_1kb_plus",
             "SM0241": "thermo_generuler_100bp", "1 Kb Plus DNA Ladder (Invitrogen)": "invitrogen_1kb_plus",
             "Promega 1kb ladder": "promega_1kb", "GeneRuler 100 bp Plus": "thermo_generuler_100bp_plus",
             "50 bp ladder (Thermo)": "thermo_generuler_50bp"}
    for name, want in cases.items():
        assert gm.resolve_ladder(name)[0]["id"] == want, name
    lad, how, assumed = gm.resolve_ladder("1 kb ladder")
    assert assumed and lad["id"] == "thermo_generuler_1kb" and "assumed" in how
    lad, how, _ = gm.resolve_ladder("1 kb Plus DNA Ladder (NEB, N3200)")   # sizes not re-read from the vendor
    assert lad["id"] == "neb_1kb_plus" and "check the datasheet" in how
    with pytest.raises(GelError, match="sizes_bp"):          # known by name only
        gm.resolve_ladder("Low Molecular Weight DNA Ladder (NEB)")
    with pytest.raises(GelError, match="not one BioAnalyst knows"):
        gm.resolve_ladder("my homemade marker")
    lad, _, _ = gm.resolve_ladder("homemade", sizes_bp=[100, 300, 200, 500])
    assert lad["sizes_bp"] == [500, 300, 200, 100]
    assert gm.find_ladder_in_text("Lane 1: GeneRuler 100 bp DNA ladder; lanes 2-9 mice")[0]["id"] == "thermo_generuler_100bp"
    assert gm.find_ladder_in_text("Lane 1 holds a protein ladder with bands at 250, 150, 100 kDa") is None


def test_ladder_matching_tolerates_missing_and_extra_bands():
    sizes = gm.ladders()["thermo_generuler_1kb_plus"]["sizes_bp"]
    rows = {s: row_of(s, 520) for s in sizes}
    rng = np.random.default_rng(0)
    # the top band ran into the well region and two small bands are too faint; a well and a weak smudge add peaks
    seen = [s for s in sizes if s not in (20000, 200, 75)]
    obs = [rows[s] + rng.normal(0, 0.3) for s in seen] + [22.0, 0.5 * (rows[3000] + rows[2000])]
    hts = [1.0] * len(seen) + [3.0, 0.25]
    m = gm.match_ladder(obs, hts, sizes)
    got = {round(sz): r for sz, r, _, _ in m["pairs"]}
    assert set(got) == set(seen), sorted(set(got) ^ set(seen))
    assert all(abs(got[s] - rows[s]) < 1.5 for s in seen)
    assert set(m["unmatched_bp"]) == {"20000", "200", "75"}
    assert 22.0 in m["extra_rows"]
    # co-migrating sizes (within 4%) count as one band
    merged = gm._merge_comigrating([1517, 1200, 1000, 517, 500, 400])
    assert [lab for _, lab in merged] == ["1517", "1200", "1000", "500/517", "400"]


def test_fit_methods_residuals_and_range():
    sizes = np.array(gm.ladders()["thermo_generuler_100bp"]["sizes_bp"], float)
    rows = row_of(sizes, 520)
    for method in gm.FIT_METHODS:
        loo = gm.loo_errors(rows, sizes, method)
        f = gm.LaneFit(rows, sizes, method, loo)
        for s in (150, 250, 450, 850):
            got, unc, st = f.size(row_of(s, 520))
            assert st == "ok" and abs(got / s - 1) < (0.02 if method != "piecewise_loglinear" else 0.04), (method, s, got)
            assert unc > 0
        assert np.isnan(loo[0]) and np.isnan(loo[-1]) and np.nanmax(np.abs(loo)) < 8
        # outside the ladder: reported as >max / <min, never a number
        assert f.size(rows[0] - 5)[2] == ">max" and f.size(rows[-1] + 5) == (None, None, "<min")
    b, a, r2, res = gm.loglinear(rows, sizes)
    assert r2 > 0.97 and len(res) == len(sizes)


# ------------------------------------------------------------------ sizing and calls
@pytest.mark.parametrize("seed", [0, 3, 7])
def test_sizing_accuracy_and_calls_on_clean_gels(seed, tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=seed)
    s = _run(d, tmp_path / "run", t)
    fit = s.ladders["gel1"]
    assert all(e["ok"] and len(e["rows"]) == 15 for e in fit["lanes"].values())     # every GeneRuler band matched
    assert all(e["rms_pct"] < 3 for e in fit["lanes"].values())
    errs = _size_errors(s, t)
    assert len(errs) >= 14
    e = np.abs([x for x, _ in errs])
    assert np.median(e) < 1.0 and e.max() < 3.0, e
    # the stated uncertainty covers the error in at least 90% of the bands (within 2 uncertainties)
    assert np.mean([abs(x) <= 2 * u for x, u in errs]) >= 0.9
    calls = s.calls["gel1"]["lanes"]
    for k, ln in enumerate(t["lanes"], 1):
        if ln["role"] in ("sample", "control"):
            assert calls[k]["call"] == ln["genotype"] and calls[k]["status"] == "ok", (k, calls[k], ln)
        elif ln["role"] == "ntc":
            assert calls[k]["call"] == "no amplification"
    assert not _codes(s) & {"gel.ntc_band", "gel.positive_control_wrong", "gel.unexpected_band", "gel.faint_lane",
                            "gel.smile", "gel.ladder_poor_fit", "gel.ladder_not_recognised"}
    n = {c: sum(1 for ln in t["lanes"] if ln["role"] == "sample" and ln["genotype"] == c) for c in ("WT", "het", "KO")}
    for c, v in n.items():
        assert s.store.get(f"gel/gel1/count/{c}").value == v
    lab = next(ln for ln in t["lanes"] if ln["role"] == "sample")
    assert s.store.get(f"gel/sample/{lab['label']}/genotype").value == lab["genotype"]


@pytest.mark.parametrize("seed", [1, 4])
def test_planted_smile_contamination_faint_lane_primer_dimer_unequal_het(seed, tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=seed, plant=("smile", "ntc_contaminated", "faint_lane", "primer_dimer", "unequal_het"))
    s = _run(d, tmp_path / "run", t)
    found = {}
    for f in s.verify():
        found.setdefault(f.code, []).append(f)
    lane = {ln["planted"]: k for k, ln in enumerate(t["lanes"], 1) if ln["planted"]}
    # smile: the two ladders disagree (tilt), which is corrected lane by lane; the curvature left is reported too
    assert found["gel.smile"][0].evidence["max_row_difference_px"] > 3
    assert "gel.smile_in_bands" in found
    # contamination: a block finding, and every sample call is unreliable
    ntc = found["gel.ntc_band"][0]
    assert ntc.severity == "block" and lane["ntc_contaminated"] in ntc.evidence["lanes"]
    calls = s.calls["gel1"]["lanes"]
    assert all(v["status"].startswith("unreliable") for k, v in calls.items() if v["role"] == "sample")
    # the faint lane: a failed PCR finding; primer dimers are excluded, so the NTC's primer dimer alone is not a band
    assert lane["faint_lane"] in found["gel.faint_lane"][0].evidence["lanes"]
    assert lane["faint_lane"] in found["gel.primer_dimer_excluded"][0].evidence["lanes"]
    # the het with unequal bands is still het, with its molar ratio (truth 4)
    het = calls[lane["unequal_het"]]
    assert het["call"] == "het" and 2.5 < het["het_molar_ratio"] < 6
    assert "gel.unequal_het" in found
    # despite the smile every call is still right (sizes within the 10% tolerance)
    for k, ln in enumerate(t["lanes"], 1):
        if ln["role"] in ("sample", "control"):
            assert calls[k]["call"] == ln["genotype"], (k, calls[k], ln)


def test_clean_ntc_with_primer_dimer_is_not_contamination(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=2, plant=("primer_dimer",))
    s = _run(d, tmp_path / "run", t)
    assert "gel.ntc_band" not in _codes(s)
    ntc = next(k for k, ln in enumerate(t["lanes"], 1) if ln["role"] == "ntc")
    assert s.calls["gel1"]["lanes"][ntc]["call"] == "no amplification"


def test_wrong_positive_control_saturated_and_unexpected_bands(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=5, plant=("wrong_control", "saturated", "unexpected"))
    s = _run(d, tmp_path / "run", t)
    found = {f.code: f for f in s.verify()}
    lane = {ln["planted"]: k for k, ln in enumerate(t["lanes"], 1) if ln["planted"]}
    pc = found["gel.positive_control_wrong"]
    assert pc.severity == "block" and pc.evidence["controls"][0]["lane"] == lane["wrong_control"]
    assert pc.evidence["controls"][0]["called"] == "het"
    sat = found["gel.saturated_band"]
    assert any(f"lane{lane['saturated']}/" in x for x in sat.samples)
    assert lane["unexpected"] in found["gel.unexpected_band"].evidence["lanes"]
    calls = s.calls["gel1"]["lanes"]
    assert calls[lane["unexpected"]]["call"] == "unexpected"
    assert any(u.startswith(("6", "7")) for u in calls[lane["unexpected"]]["unexpected"])   # ~650 bp
    # a saturated band is sized but has no intensity stored
    k = lane["saturated"]
    sb = [b for b in s.bands["gel1"]["lanes"][k]["bands"] if "saturated" in b["flags"]][0]
    assert sb["size_bp"] and s.store.get(f"gel/gel1/lane{k}/band{sb['band']}/intensity") is None
    assert s.store.get(f"gel/gel1/lane{k}/band{sb['band']}/size_bp") is not None


def test_jpeg_inverted_gel_flagged_non_quantitative_and_still_sized(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=1, inverted=True, jpeg=True, ladder="thermo_generuler_100bp", two_ladders=False)
    s = _run(d, tmp_path / "run", t)
    g = s.gel("gel1")
    assert g.inverted and not g.quantitative
    assert "gel.non_quantitative" in _codes(s)
    e = np.abs([x for x, _ in _size_errors(s, t)])
    assert np.median(e) < 1.5 and e.max() < 4
    calls = s.calls["gel1"]["lanes"]
    assert all(calls[k]["call"] == ln["genotype"] for k, ln in enumerate(t["lanes"], 1)
               if ln["role"] in ("sample", "control"))


def test_tolerance_setting_changes_the_calls(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=0)
    s = _run(d, tmp_path / "run", t, genotype=False)
    # expected sizes 8% off the real products: matched at 10% tolerance, unexpected at 5%
    off = {"WT": [324], "KO": [486]}
    r10 = s.genotype("gel1", off, tolerance_pct=10)
    assert all(x["call"] != "unexpected" for x in r10["lanes"] if x["bands"])
    r5 = s.genotype("gel1", off, tolerance_pct=5)
    assert all(x["call"] == "unexpected" for x in r5["lanes"] if x["bands"])
    assert "gel.unexpected_band" in _codes(s)
    # alleles closer than twice the tolerance are flagged
    s.genotype("gel1", {"A": [300], "B": [330]}, tolerance_pct=10)
    assert "gel.alleles_too_close" in _codes(s)


# ------------------------------------------------------------------ digests, doublets, lanes, ladder failures
def test_digest_partial_and_wrong_clone(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=2, kind="digest", n_samples=8, plant=("partial_digest", "wrong_clone"))
    s = _run(d, tmp_path / "run", t)
    r = s.digest("gel1", {"*": [3000, 1500]}, uncut_bp=4500)
    v = {x["lane"]: x["verdict"] for x in r["lanes"]}
    lane = {ln["planted"]: k for k, ln in enumerate(t["lanes"], 1) if ln["planted"]}
    assert v[lane["partial_digest"]] == "partial digest"
    assert v[lane["wrong_clone"]].startswith("missing fragment")
    assert sum(1 for x in v.values() if x == "as expected") == 6
    codes = _codes(s)
    assert {"gel.partial_digest", "gel.digest_missing_fragment"} <= codes
    assert s.store.get(f"gel/gel1/lane{lane['partial_digest']}/digest").value == "partial digest"


def test_close_fragments_resolved_as_a_doublet(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=3, kind="digest", n_samples=4, fragments=[1500, 1330])
    s = _run(d, tmp_path / "run", t)
    k = 3
    bands = [b for b in s.bands["gel1"]["lanes"][k]["bands"] if b["status"] == "ok"]
    sizes = sorted(b["size_bp"] for b in bands)
    assert len(sizes) == 2, [(b["size_text"], b["flags"]) for b in bands]
    assert abs(sizes[0] / 1330 - 1) < 0.04 and abs(sizes[1] / 1500 - 1) < 0.04
    # two bands closer than their width (one broad peak) are split by the two-Gaussian fit; one band is not
    y = np.arange(80, dtype=float)
    sig = 2.5
    two = np.exp(-0.5 * ((y - 37) / sig) ** 2) + 0.7 * np.exp(-0.5 * ((y - 44) / sig) ** 2)
    pk = gm._peaks(two, 0.002, 0.01)[0]
    parts = gm._split_doublet(two, pk, 2.355 * sig)
    assert parts is not None and abs(parts[0][0] - 37) < 1 and abs(parts[1][0] - 44) < 1
    assert abs(parts[1][1] / parts[0][1] - 0.7) < 0.1
    one = np.exp(-0.5 * ((y - 40) / sig) ** 2)
    assert gm._split_doublet(one, gm._peaks(one, 0.002, 0.01)[0], 2.355 * sig) is None


def test_lane_count_mismatch_and_tilted_lanes(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=0)
    s = GelSession(ArtifactStore(tmp_path / "r1"))
    s.figures = False
    s.load(find_images(d))
    labels = [ln["label"] for ln in t["lanes"]][:-2]           # the sheet lists two lanes fewer than the gel has
    s.detect_lanes("gel1", lane_labels=labels)
    f = [x for x in s.findings if x.code == "gel.lane_count_mismatch"]
    assert f and f[0].evidence["lanes_on_sheet"] == len(labels)
    d2 = tmp_path / "tilt"
    make_gel(d2, seed=0, shear_px=14)
    s2 = GelSession(ArtifactStore(tmp_path / "r2"))
    s2.figures = False
    s2.load(find_images(d2))
    s2.detect_lanes("gel1", n_lanes=len(t["lanes"]))
    assert "gel.tilted_lanes" in {x.code for x in s2.findings}
    assert "gel.tilted_lanes" not in {x.code for x in s.findings}


def test_wrong_ladder_is_not_recognised_and_blocks_sizing(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=0)
    s = GelSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(find_images(d))
    s.detect_lanes("gel1", n_lanes=len(t["lanes"]))
    r = s.ladder("gel1", [1], "GeneRuler 50 bp DNA Ladder")
    codes = {f.code: f for f in s.findings}
    bad = codes.get("gel.ladder_not_recognised") or codes.get("gel.ladder_poor_fit")
    assert bad is not None, r
    if "gel.ladder_not_recognised" in codes and codes["gel.ladder_not_recognised"].severity == "block":
        s.detect_bands("gel1")
        assert all(b["size_bp"] is None for lv in s.bands["gel1"]["lanes"].values() for b in lv["bands"])
        with pytest.raises(GelError, match="no recognised ladder"):
            s.genotype("gel1", ALLELES)


# ------------------------------------------------------------------ detection
def test_gel_folder_told_from_western_blot_and_histology(tmp_path):
    from benchanalyst.detect import detect_folder
    from benchanalyst.synth_ihc import make_images
    from benchanalyst.synth_westernblot import make_blot
    make_gel(tmp_path / "gel", seed=0)
    make_blot(tmp_path / "blot", seed=0)
    make_images(tmp_path / "ihc", seed=1, n_images=2, n_samples=1, size=128)
    dg = detect_folder(tmp_path / "gel")
    assert dg["assay"] == "gel" and dg["confidence"] == "high", dg["evidence"]
    assert any("DNA ladder named" in e for e in dg["evidence"]) and dg["sheet_votes"]["gel"] >= 3
    assert detect_folder(tmp_path / "blot")["assay"] == "westernblot"
    assert detect_folder(tmp_path / "ihc")["assay"] != "gel"
    assert gm.folder_is_gel(tmp_path / "gel")
    assert not gm.folder_is_gel(tmp_path / "blot") and not gm.folder_is_gel(tmp_path / "ihc")
    # a sheet that names a DNA ladder and bp sizes wins over a stray 'blot' word; a protein sheet stays a blot
    ev = gm.gel_evidence("Colony PCR on a 1% agarose gel; GeneRuler 1 kb ladder in lane 1; insert 1.2 kb. Blot later.",
                         ["colony_pcr.tif"])
    assert ev["is_gel"]
    assert not gm.gel_evidence("Western blot of pAKT (60 kDa), GAPDH loading control, protein ladder", ["blot1.tif"])["is_gel"]
    # no sheet: file names alone give a low-confidence guess
    ev = gm.gel_evidence("", ["genotyping_gel_2026-11-30.tif"])
    assert ev["is_gel"] and ev["confidence"] == "low"
    assert not gm.gel_evidence("", ["slide_03.tif"])["is_gel"]


def test_draft_sheet_and_start_questions(tmp_path):
    from benchanalyst.detect import detect_folder
    from benchanalyst.start_sheet import suggestions
    make_gel(tmp_path / "gel", seed=0)
    (tmp_path / "gel" / "experiment.md").unlink()
    (tmp_path / "gel" / "genotyping_gel.tif").write_bytes((tmp_path / "gel" / "gel1.tif").read_bytes())
    (tmp_path / "gel" / "gel1.tif").unlink()
    d = detect_folder(tmp_path / "gel")
    assert d["assay"] == "gel" and d["confidence"] == "low"
    assert "Expected bands: TODO" in d["draft_sheet"] and "genotypes.csv" in d["draft_sheet"]
    q = suggestions(d)
    assert len(q) == 4 and "genotype" in q[0].lower()


# ------------------------------------------------------------------ the agent, replay, review
def _steps(t, report, review=False):
    n = len(t["lanes"])
    labels = [ln["label"] for ln in t["lanes"]]

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat in the report"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "gel/"})]
    return [
        [("read_file", {"name": "experiment.md"})],
        [("gel_load", {})],
        [("gel_detect_lanes", {"gel": "gel1", "n_lanes": n, "lane_labels": labels})],
        [("gel_ladder", {"gel": "gel1", "lanes": [1, n], "ladder": LADDER_NAMES[t["ladder"]]})],
        [("gel_detect_bands", {"gel": "gel1"})],
        [("gel_genotype", {"gel": "gel1", "alleles": ALLELES, "controls": _controls(t)})],
        *([[("review_gel", {"note": "Please check lane 3."})]] if review else []),
        [("gel_write_table", {"filename": "genotypes.csv", "what": "genotypes",
                              "columns": {"lane": "lane", "sample": "sample", "genotype": "genotype"}})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]


def test_agent_run_end_to_end_and_replay(tmp_path):
    d = tmp_path / "gel"
    t = make_gel(d, seed=4, plant=("primer_dimer", "faint_lane"))
    k = next(i for i, ln in enumerate(t["lanes"], 1) if ln["role"] == "sample" and not ln["planted"])
    report = (f"Genotypes from band sizes (WT 300 bp, KO 450 bp). Lane {k} ({t['lanes'][k - 1]['label']}) is "
              f"[[gel/gel1/lane{k}/genotype]]; its band is [[gel/gel1/lane{k}/band1/size]]. WT pups: "
              f"[[gel/gel1/count/WT]], het [[gel/gel1/count/het]], KO [[gel/gel1/count/KO]]. The ladder's leave-one-out "
              f"error was [[gel/gel1/ladder/lane1/rms_pct]]%. One lane is faint (a failed PCR) and primer dimers were "
              "excluded. [[gel/gel1/fig/annotated]]")
    out = tmp_path / "run"
    client = ScriptedClient(_steps(t, report))
    meta = agent.analyze(d, out, AgentConfig(max_turns=25), client=client)
    assert meta["finished"], meta
    assert meta["tool_errors"] == 0
    # the gel note and gel tools are offered for a gel folder
    sysmsg = client.seen[0][0]["content"]
    assert "The data folder holds DNA gel images" in sysmsg
    df = pd.read_csv(out / "genotypes.csv")
    assert list(df.columns) == ["lane", "sample", "genotype"]
    truth = {i: ln["genotype"] for i, ln in enumerate(t["lanes"], 1) if ln["role"] in ("sample", "control")}
    got = df.set_index("lane").genotype
    assert all(got[i] == g for i, g in truth.items())
    rep = (out / "report.md").read_text()
    assert "[[" not in rep and "gel.faint_lane" in rep
    figs = {x["id"] for x in json.loads((out / "artifacts.json").read_text()) if x["kind"] == "figure"}
    assert {"gel/gel1/fig/annotated", "gel/gel1/fig/ladder_fit", "gel/gel1/fig/genotype_table"} <= figs
    # replay the recorded recipe without the model: the same numbers and calls
    recipe = json.loads((out / "recipe.json").read_text())["assays"]["gel"]
    replay(recipe, d, ArtifactStore(tmp_path / "rep"))
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] in ("number", "text") and x["id"].startswith("gel/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] in ("number", "text")}
    assert a == b and len(a) > 80
    assert "gel.replay(" in (out / "reproduce.py").read_text()
    text = methods_text(json.loads((out / "recipe.json").read_text()))
    for want in ("GeneRuler 1 kb Plus DNA Ladder (Thermo SM1331)", "monotone cubic spline", "two ladder lanes",
                 "within 10% of its expected size", "primer dimers"):
        assert want in text, (want, text)
    from benchanalyst.methods import methods_markdown
    md = methods_markdown(out)
    assert "**DNA gel electrophoresis.**" in md and "Fritsch FN" in md


def test_no_gel_tools_for_other_folders(tmp_path):
    from benchanalyst.synth_westernblot import make_blot
    d = tmp_path / "blot"
    make_blot(d, seed=0)
    tools_seen = []

    class Client(ScriptedClient):
        def create(self, model, messages, tools=None, **kw):
            if tools is not None:
                tools_seen.append({tl["function"]["name"] for tl in tools})
            return super().create(model, messages, tools=tools, **kw)
    client = Client([[("finish", {"report": "nothing"})]])
    agent.analyze(d, tmp_path / "run", AgentConfig(max_turns=2), client=client)
    assert "DNA gel images" not in client.seen[0][0]["content"]
    assert tools_seen and not any(n.startswith("gel_") or n == "review_gel" for n in tools_seen[0])
    assert "wb_load" in tools_seen[0]


def test_review_corrects_a_call_and_regate_keeps_it(tmp_path):
    from benchanalyst import revise
    from benchanalyst import tools as T
    d = tmp_path / "gel"
    t = make_gel(d, seed=0)
    k = next(i for i, ln in enumerate(t["lanes"], 1) if ln["role"] == "sample")
    new_call = "KO" if t["lanes"][k - 1]["genotype"] != "KO" else "WT"
    seen = []

    def reviewer(req):
        seen.append(req)
        g = req["gels"][0]
        assert g["image"]["path"].endswith(".png") and g["calls"][str(k)]["call"] == t["lanes"][k - 1]["genotype"]
        assert "het" in g["call_options"] and g["ladder"]["product"].startswith("GeneRuler")
        return {"decision": "adjust", "calls": {"gel1": {str(k): new_call}}, "exclude_lanes": {"gel1": [k + 1]},
                "comment": "lane mislabelled"}
    ws = T.Workspace(d, tmp_path / "run")
    ws.review_handler = reviewer
    for name, args in [("gel_load", {}), ("gel_detect_lanes", {"gel": "gel1", "n_lanes": len(t["lanes"])}),
                       ("gel_ladder", {"gel": "gel1", "lanes": [1, len(t["lanes"])], "ladder": "SM1331"}),
                       ("gel_detect_bands", {"gel": "gel1"}),
                       ("gel_genotype", {"gel": "gel1", "alleles": ALLELES, "controls": _controls(t)})]:
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    txt, err = T.execute(ws, "review_gel", {"note": "check"})
    assert not err, txt
    res = json.loads(txt)
    assert res["now"]["gel1"][str(k)]["call"] == new_call
    assert res["now"]["gel1"][str(k)]["status"].startswith("corrected in review")
    assert res["now"]["gel1"][str(k + 1)]["status"].startswith("excluded")
    assert ws.store.get(f"gel/gel1/lane{k}/genotype").value == new_call
    assert ws.reviews[-1]["applied"]["changes"]
    # the review card's changes as a regate (Adjust on a finished analysis): the same correction without the model
    ch = revise.changes_from_review("gel", {"calls": {"gel1": {str(k): new_call}}})
    assert ch[0]["kind"] == "gel_calls"
    args, keys = gm.apply_changes_to_call("gel_genotype", {"gel": "gel1", "alleles": ALLELES}, ch)
    assert args["overrides"] == {str(k): new_call} and keys
    assert "gel_calls" in revise.CHANGE_TEXT and any(r[0] == "review_gel" for r in revise.REVIEW_TOOLS)
    assert any(r[0] == "review_gel" for r in T.REVIEW_FOR)


def test_tool_errors_are_readable(tmp_path):
    from benchanalyst import tools as T
    d = tmp_path / "gel"
    make_gel(d, seed=0)
    ws = T.Workspace(d, tmp_path / "out")
    txt, err = T.execute(ws, "gel_detect_lanes", {"gel": "gel1"})
    assert err and "gel_load" in txt
    T.execute(ws, "gel_load", {})
    txt, err = T.execute(ws, "gel_detect_bands", {"gel": "gel1"})
    assert err and "detect lanes" in txt
    T.execute(ws, "gel_detect_lanes", {"gel": "gel1", "n_lanes": 15})
    txt, err = T.execute(ws, "gel_genotype", {"gel": "gel1", "alleles": ALLELES})
    assert err and "gel_detect_bands" in txt
    txt, err = T.execute(ws, "gel_ladder", {"gel": "gel1", "lanes": [1], "ladder": "NEB Low Molecular Weight"})
    assert err and "sizes_bp" in txt
    assert truth_path(d).exists() and not (d / truth_path(d).name).exists()
