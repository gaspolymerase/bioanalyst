"""qPCR: file formats (RDML, QuantStudio xlsx, CFX, LightCycler), melt curves, reference-gene stability,
absolute quantification, error propagation, inter-run calibration, the review tool and new versions."""

import json
import zipfile

import numpy as np
import pytest

from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst import tools_qpcr  # noqa: F401
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import qpcr, qpcr_io
from benchanalyst.assays import qpcr_methods as qm
from benchanalyst.synth_qpcr import make_quantstudio_xlsx, make_run
from conftest import ScriptedClient

REFS = ["GAPDH", "ACTB"]


def _codes(s):
    return {f.code: f for f in s.findings}


# ------------------------------------------------------------------ RDML
def _rdml(path, version="1.1", zipped=True, melt=True):
    """A small RDML file: 2 samples x 2 targets in duplicate, a 3-point standard series, an NTC whose Cq is the last
    cycle (= no Cq), amplification and melt points."""
    cyc = np.arange(1, 41)
    temps = np.arange(65, 95.01, 0.5)

    def adp(ct):
        f = 2 / (1 + np.exp(-(cyc - ct - 3) / 1.5)) if ct else np.zeros(len(cyc))
        return "".join(f"<adp><cyc>{c}</cyc><fluor>{v:.4f}</fluor></adp>" for c, v in zip(cyc, f))

    def mdp(tm):
        f = 1 / (1 + np.exp((temps - tm) / 0.5)) if tm else 0.01 * np.ones(len(temps))
        return "".join(f"<mdp><tmp>{t}</tmp><fluor>{v:.5f}</fluor></mdp>" for t, v in zip(temps, f))

    if version == "1.0":
        qty = '<quantity><value>{q}</value><unit>cop</unit></quantity>'
        samples = ('<sample id="ctl"><type>unkn</type></sample><sample id="trt"><type>unkn</type></sample>'
                   '<sample id="NTC"><type>ntc</type></sample>'
                   + "".join(f'<sample id="S{q}"><type>std</type>{qty.format(q=q)}</sample>' for q in (1000, 100, 10)))
    else:
        samples = ('<sample id="ctl"><type>unkn</type><annotation><property>group</property><value>control</value>'
                   '</annotation></sample><sample id="trt"><type>unkn</type></sample>'
                   '<sample id="NTC"><type>ntc</type></sample>'
                   + "".join(f'<sample id="S{q}"><type>std</type><quantity><value>{q}</value><unit>cop</unit>'
                             f'</quantity></sample>' for q in (1000, 100, 10)))
    targets = ('<target id="REF"><type>ref</type><amplificationEfficiency>1.95</amplificationEfficiency>'
               '<meltingTemperature>84.0</meltingTemperature></target>'
               '<target id="GOI"><type>toi</type><meltingTemperature>80.0</meltingTemperature></target>')
    reacts, i = [], 0
    plan = [("ctl", "REF", 20.0), ("ctl", "REF", 20.1), ("ctl", "GOI", 25.0), ("ctl", "GOI", 25.1),
            ("trt", "REF", 20.0), ("trt", "REF", 20.05), ("trt", "GOI", 23.0), ("trt", "GOI", 23.1),
            ("S1000", "GOI", 22.0), ("S100", "GOI", 25.32), ("S10", "GOI", 28.64), ("NTC", "GOI", 40.0)]
    for smp, tar, ct in plan:
        i += 1
        rid = f"A{i}" if version == "1.0" else str(i)
        tm = None if smp == "NTC" else (84.0 if tar == "REF" else 80.0)
        reacts.append(f'<react id="{rid}"><sample id="{smp}"/><data><tar id="{tar}"/><cq>{ct}</cq>{adp(ct)}'
                      + (mdp(tm) if melt else "") + "</data></react>")
    fmt = ("<pcrFormat>free format</pcrFormat>" if version == "1.0" else
           "<pcrFormat><rows>8</rows><columns>12</columns><rowLabel>ABC</rowLabel><columnLabel>123</columnLabel>"
           "</pcrFormat>")
    xml = (f'<rdml xmlns="http://www.rdml.org" version="{version}">{samples}{targets}'
           f'<experiment id="exp"><run id="run1">{fmt}{"".join(reacts)}</run></experiment></rdml>')
    if zipped:
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("rdml_data.xml", xml)
    else:
        path.write_text(xml)
    return path


@pytest.mark.parametrize("version,zipped", [("1.0", True), ("1.1", True), ("1.3", False)])
def test_rdml_versions(tmp_path, version, zipped):
    p = _rdml(tmp_path / "plate.rdml", version, zipped)
    plates = qpcr_io.read_file(p)
    assert len(plates) == 1
    w = plates[0].wells
    assert len(w) == 12 and set(w.task) == {"unknown", "standard", "ntc"}
    assert w.loc[w["sample"] == "S100", "quantity"].iloc[0] == 100
    assert not w.loc[w.task == "ntc", "detected"].any()          # Cq at the last cycle = no Cq
    assert list(w.well[:3]) == ["A1", "A2", "A3"]                 # react id 1, 2, 3 on an 8 x 12 plate
    assert plates[0].reference_targets == ["REF"] and plates[0].efficiencies["REF"] == pytest.approx(95)
    assert len(plates[0].amp) == 12 and len(plates[0].melt) == 12
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    d = s.load(["plate.rdml"], lambda n: tmp_path / n)
    assert d["reference_genes_in_file"] == ["REF"] and d["melt"]["curves"] == 12
    assert d["efficiencies_in_file_pct"]["REF"] == pytest.approx(95)
    tm = s.melt_table.set_index("well")
    assert abs(tm.loc["A3", "tm"] - 80.0) < 0.3 and abs(tm.loc["A1", "tm"] - 84.0) < 0.3
    assert not [f for f in s.findings if f.code.startswith("qpcr.melt")], s.findings
    s.standard_curve()
    assert s.curves["GOI"]["efficiency_pct"] == pytest.approx(100, abs=1)
    # the file's efficiency for REF is used (with the standard curve's for GOI)
    res = s.relative_expression(["REF"], control_samples=["ctl"], method="qbase")
    assert res["efficiency_source"] == {"REF": "file", "GOI": "standard curve"}
    fc = s.expr.set_index("sample").fold_change
    assert fc["ctl"] == pytest.approx(1) and 3.5 < fc["trt"] < 4.5


def test_rdml_multi_run_and_file_exclusion(tmp_path):
    xml = ('<rdml xmlns="http://www.rdml.org" version="1.2"><sample id="a"><type>unkn</type></sample>'
           '<target id="T"><type>toi</type></target><experiment id="e">'
           + "".join(f'<run id="plate {k}"><pcrFormat><rows>8</rows><columns>12</columns><rowLabel>ABC</rowLabel>'
                     f'<columnLabel>123</columnLabel></pcrFormat>'
                     + "".join(f'<react id="{i}"><sample id="a"/><data><tar id="T"/><cq>{20 + k + 0.01 * i}</cq>'
                               + ('<excl>bubble</excl>' if (k, i) == (1, 2) else "") + "</data></react>"
                               for i in (1, 2, 3)) + "</run>" for k in (1, 2))
           + "</experiment></rdml>")
    (tmp_path / "two.rdml").write_text(xml)
    plates = qpcr_io.read_file(tmp_path / "two.rdml")
    assert [p.name for p in plates] == ["plate 1", "plate 2"]
    w = qpcr.read_export(tmp_path / "two.rdml")
    assert set(w.well.str.split(":").str[0]) == {"plate_1", "plate_2"}
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["two.rdml"], lambda n: tmp_path / n)
    assert s.excluded_wells == {"plate_1:A2": "excluded in the file: bubble"}
    assert "qpcr.multi_plate_no_irc" in _codes(s)          # the same target on two plates, no calibrator
    assert s.reps.iloc[0].n_used == 5


# ------------------------------------------------------------------ QuantStudio workbook with melt and amp data
def test_quantstudio_xlsx_melt_flags(tmp_path):
    info = make_quantstudio_xlsx(tmp_path / "qs", seed=3, melt_plant=("primer_dimer", "tm_shift", "ntc_dimer"))
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    d = s.load(["run.xlsx"], lambda n: tmp_path / "qs" / n)
    assert d["formats"] == {"run.xlsx": "quantstudio"} and d["amplification_curves"] == d["wells"]
    found = _codes(s)
    pd_ = found["qpcr.melt_extra_peak"]
    assert pd_.severity == "warn" and {x["well"] for x in pd_.evidence["wells"]} == set(info["melt_planted"]["primer_dimer"])
    assert all(x["kind"] == "primer-dimer" for x in pd_.evidence["wells"])
    sh = found["qpcr.melt_tm_shift"]
    assert [x["well"] for x in sh.evidence["wells"]] == info["melt_planted"]["tm_shift"]
    ntc = found["qpcr.ntc_primer_dimer"]
    assert ntc.severity == "info" and ntc.evidence["wells"] == info["melt_planted"]["ntc_dimer"]
    assert "qpcr.ntc_melt_product" not in found
    for t, tm in info["melt_tm"].items():
        assert abs(s.store.get(f"qpcr/{t}/melt/tm_median").value - tm) < 0.3
    # stricter limits flag fewer wells; the tool records the op and replaces the old melt findings
    res = s.melt_curves(secondary_ratio=0.5, tm_tolerance=4)
    assert "qpcr.melt_extra_peak" not in _codes(s) and "qpcr.melt_tm_shift" not in _codes(s)
    assert res["params"]["secondary_ratio"] == 0.5
    rep = qpcr.replay(s.recipe(), tmp_path / "qs", ArtifactStore(tmp_path / "rep"))
    assert set(_codes(rep)) == set(_codes(s))
    assert "Melt curves" in qpcr.methods_text(s.recipe()) and "50%" in qpcr.methods_text(s.recipe())


def test_ntc_specific_product_in_melt(tmp_path):
    """An NTC whose melt peak sits at the product's Tm is contamination (and its Ct is a block finding)."""
    info = make_quantstudio_xlsx(tmp_path / "qs", seed=5, plant=("ntc_contamination",))
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["run.xlsx"], lambda n: tmp_path / "qs" / n)
    f = _codes(s)
    assert f["qpcr.ntc_contamination"].severity == "block"
    assert f["qpcr.ntc_melt_product"].samples == ["IL6"]
    del info


# ------------------------------------------------------------------ Bio-Rad CFX and LightCycler
def test_cfx_export_set(tmp_path):
    """Quantification Cq Results with an empty Target column (genes in 'Gene'), a Melt Curve Peak Results table and a
    wide Melt Curve Derivative Results table, loaded together."""
    rows = ["Well,Fluor,Target,Content,Sample,Biological Set Name,Gene,Cq,Cq Mean"]
    melt_peaks = ["Well,Fluor,Content,Target,Sample,Melt Temperature,Peak Height,Begin Temperature,End Temperature"]
    wells, k = [], 0
    for smp, ref, goi in (("c1", 18.0, 24.0), ("c2", 18.1, 24.2), ("t1", 18.0, 22.0), ("t2", 18.2, 22.1)):
        for gene, ct in (("hprt", ref), ("goi", goi)):
            for rep in range(2):
                k += 1
                w = f"{'ABCDEFGH'[(k - 1) // 12]}{(k - 1) % 12 + 1:02d}"
                wells.append((w, gene))
                rows.append(f"{w},SYBR,,Unkn,{smp},,{gene},{ct + 0.05 * rep},{ct}")
                tm = 82.0 if gene == "hprt" else 79.0
                melt_peaks.append(f"{w},SYBR,Unkn,,{smp},{tm},250,70,90")
                if (smp, gene, rep) == ("t2", "goi", 1):
                    melt_peaks.append(f"{w},SYBR,Unkn,,{smp},72.5,120,68,75")      # a second peak at 48%
    (tmp_path / "run -  Quantification Cq Results.csv").write_text("\n".join(rows) + "\n")
    (tmp_path / "run -  Melt Curve Peak Results.csv").write_text("\n".join(melt_peaks) + "\n")
    temps = np.arange(65, 95.01, 0.5)
    der = [",Temperature," + ",".join(w for w, _ in wells)]
    for t in temps:
        der.append(f",{t}," + ",".join(f"{300 * np.exp(-((t - (82 if g == 'hprt' else 79)) / 0.8) ** 2):.3f}"
                                       for _, g in wells))
    (tmp_path / "run -  Melt Curve Derivative Results_SYBR.csv").write_text("\n".join(der) + "\n")
    ws = T.Workspace(tmp_path, tmp_path / "out")
    out, err = T.execute(ws, "qpcr_load", {})
    assert not err, out
    r = json.loads(out)
    assert len(r["files"]) == 3 and r["targets"] == ["goi", "hprt"]
    s = ws.assays["qpcr"]
    assert len(s.melt_raw) == len(wells) and len(s.instrument_peaks) == len(wells) + 1
    assert set(s.melt_table.source) == {"curve"}           # curves win over the peak table when both exist
    assert abs(s.melt_table.set_index("well").loc["A1", "tm"] - 82) < 0.2
    # the peak table alone (no curves): a second instrument peak above 20% is flagged
    (tmp_path / "run -  Melt Curve Derivative Results_SYBR.csv").unlink()
    s2 = qpcr.QpcrSession(ArtifactStore(tmp_path / "o2"))
    s2.load(["run -  Quantification Cq Results.csv", "run -  Melt Curve Peak Results.csv"], lambda n: tmp_path / n)
    f = _codes(s2)["qpcr.melt_extra_peak"]
    assert f.samples == ["t2"] and f.evidence["wells"][0]["tm2"] == 72.5
    assert f.evidence["wells"][0]["kind"] == "primer-dimer"


def test_lightcycler_text(tmp_path):
    lines = ["Experiment: run1  Selected Filter: SYBR Green I / HRM Dye (465-510)",
             "Include\tColor\tPos\tName\tCp\tConcentration\tStandard\tStatus"]
    for i, (name, cp, std) in enumerate([("std1", 20.0, 1000), ("std2", 23.3, 100), ("std3", 26.6, 10),
                                         ("x", 24.1, ""), ("x", 24.2, ""), ("H2O", "", "")]):
        lines.append(f"True\t255\tA{i + 1}\t{name}\t{cp}\t\t{std}\t")
    (tmp_path / "lc.txt").write_text("\n".join(lines) + "\n")
    w = qpcr.read_export(tmp_path / "lc.txt")
    assert list(w.task) == ["standard"] * 3 + ["unknown"] * 2 + ["ntc"]
    assert w.target.iloc[0].startswith("SYBR") and w.quantity.iloc[1] == 100
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["lc.txt"], lambda n: tmp_path / n)
    s.standard_curve()
    a = s.absolute_quantification(unit="copies")
    q = next(v for k, v in s.store.items.items() if k.endswith("/x/quantity"))
    assert 30 < q.value < 60 and a["unit"] == "copies"


# ------------------------------------------------------------------ reference genes
def test_genorm_normfinder_known_values():
    # geNorm on a hand-checkable matrix: gene c varies, a and b move together
    L = np.array([[0, 0, 0], [1, 1, 3], [2, 2, 1], [3, 3, 5]], float)
    r = qm.genorm(L, ["a", "b", "c"])
    v_ac = np.std(L[:, 0] - L[:, 2], ddof=1)
    assert r["M"]["a"] == pytest.approx(v_ac / 2) and r["M"]["c"] == pytest.approx(v_ac)
    assert r["ranking"][-1] == "c" and set(r["ranking"][:2]) == {"a", "b"}
    assert r["V"][2] == pytest.approx(np.std((L[:, :2].mean(1) - L.mean(1)), ddof=1))
    # NormFinder: a gene shifted in one group is the least stable with groups, not without
    rng = np.random.default_rng(1)
    n = 20
    base = rng.normal(0, 1, (n, 1))                 # sample input amount, shared
    X = base + rng.normal(0, 0.1, (n, 5))
    X[:, 4] += np.r_[np.zeros(10), np.ones(10) * 1.0]     # gene 5 responds to the treatment
    X[:, 3] += rng.normal(0, 0.4, n)                       # gene 4 is noisy
    grp = ["a"] * 10 + ["b"] * 10
    g = qm.normfinder(X, list("ABCDE"), grp)
    assert max(g["stability"], key=g["stability"].get) == "E"
    u = qm.normfinder(X, list("ABCDE"))
    assert u["stability"]["D"] > u["stability"]["A"]
    assert set(g["best_pair"]) <= set("ABC")


def test_reference_stability_session(tmp_path):
    task = tmp_path / "d"
    info = make_run(task, seed=2)
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["results.csv"], lambda n: task / n)
    res = s.reference_stability(["GAPDH", "ACTB", "IL6", "TNF"], groups=info["samples"], current=["GAPDH", "ACTB"])
    assert res["normfinder"]["groups"] == ["LPS", "vehicle"]
    # IL6 (8-fold up) and TNF (2-fold down) are not reference genes: geNorm and NormFinder rank them last
    assert set(res["genorm"]["ranking"][-2:]) == {"IL6", "TNF"}
    assert set(res["normfinder"]["ranking"][-2:]) == {"IL6", "TNF"}
    # a reference shifted by the treatment: NormFinder (with groups) puts it behind the stable one
    task2 = tmp_path / "d2"
    info2 = make_run(task2, seed=2, plant=("unstable_reference",))
    s2 = qpcr.QpcrSession(ArtifactStore(tmp_path / "o2"))
    s2.load(["results.csv"], lambda n: task2 / n)
    r2 = s2.reference_stability(["GAPDH", "ACTB", "IL6", "TNF"], groups=info2["samples"])
    assert r2["normfinder"]["stability"]["GAPDH"] > r2["normfinder"]["stability"]["ACTB"]
    assert s.store.get("qpcr/refs/GAPDH/genorm_M").value == pytest.approx(res["genorm"]["M"]["GAPDH"], abs=1e-4)
    assert "V2/3" in res["genorm"]["V"]
    tab = s.table("reference_stability")
    assert list(tab.columns[:3]) == ["gene", "genorm_M", "genorm_rank"] and tab.current.sum() == 2
    # with several reference genes, relative_expression stores geNorm M of the chosen ones
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle")
    assert s.refstab["current"] == REFS and s.refstab["genes"] == ["GAPDH", "ACTB", "IL6", "TNF"]
    with pytest.raises(qpcr.QpcrError, match="not targets"):
        s.reference_stability(["GAPDH", "NOPE"])


# ------------------------------------------------------------------ absolute quantification
def test_absolute_quantification_lod_loq(tmp_path):
    rng = np.random.default_rng(4)
    lines = ["Well Position,Sample Name,Target Name,Task,CT,Quantity"]
    k = 0

    def well():
        nonlocal k
        k += 1
        return f"{'ABCDEFGHIJKLMNOP'[(k - 1) // 24]}{(k - 1) % 24 + 1}"
    for q in (1e6, 1e5, 1e4, 1e3, 1e2, 10, 1):
        for rep in range(4):
            ct = 38 - 3.32 * np.log10(q) + rng.normal(0, 0.1 if q >= 100 else 0.6)
            if q == 1 and rep < 2:
                ct = "Undetermined"                         # half the replicates at 1 copy fail
            lines.append(f"{well()},STD{q:g},vir,STANDARD,{ct if isinstance(ct, str) else f'{ct:.3f}'},{q:g}")
    for smp, q in (("s1", 5e4), ("s2", 300), ("s3", 3)):
        for rep in range(3):
            lines.append(f"{well()},{smp},vir,UNKNOWN,{38 - 3.32 * np.log10(q) + rng.normal(0, 0.1):.3f},")
    (tmp_path / "abs.csv").write_text("\n".join(lines) + "\n")
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["abs.csv"], lambda n: tmp_path / n)
    res = s.absolute_quantification(unit="copies")
    t = res["targets"]["vir"]
    assert t["lod"] == 10 and t["loq"] in (100, 10) and t["dynamic_range_log10"] >= 4
    q = s.abs_table.set_index("sample")
    assert abs(np.log10(q.loc["s1", "quantity"] / 5e4)) < 0.1 and q.loc["s1", "status"] == "ok"
    assert q.loc["s3", "status"].startswith("below")
    assert s.store.get("qpcr/vir/s1/quantity").unit == "copies"
    assert "qpcr.quantity_outside_range" in _codes(s)
    assert "limit of quantification" in qpcr.methods_text(s.recipe())


# ------------------------------------------------------------------ error propagation and qbase
def test_qbase_matches_livak_and_propagates_error(tmp_path):
    task = tmp_path / "d"
    info = make_run(task, seed=3)
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["results.csv"], lambda n: task / n)
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", method="livak")
    lv = s.expr.set_index(["sample", "target"])
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", method="qbase")
    qb = s.expr.set_index(["sample", "target"])
    # no efficiency measured: qbase assumes 100%, so its CNRQ equals 2^-ddCt
    assert np.allclose(qb.fold_change, lv.fold_change)
    # the SE of one sample by hand: SE(mean Ct) of target and both references, plus the control mean's
    R = s.reps.set_index(["sample", "target"])
    ctrl = [x for x, g in info["samples"].items() if g == "vehicle"]

    def var(smp):
        return R.loc[(smp, "IL6")].ct_se ** 2 + (R.loc[(smp, "GAPDH")].ct_se ** 2 + R.loc[(smp, "ACTB")].ct_se ** 2) / 4
    want = np.sqrt(var("T01") + sum(var(c) for c in ctrl) / len(ctrl) ** 2)
    assert qb.loc[("T01", "IL6"), "log2_fold_change_se"] == pytest.approx(want)
    lo, hi = qb.loc[("T01", "IL6"), ["fc_ci_low", "fc_ci_high"]]
    assert lo < qb.loc[("T01", "IL6"), "fold_change"] < hi
    assert s.store.get("qpcr/IL6/T01/fold_change_ci_high").value == pytest.approx(hi)
    assert "qbase+" in qpcr.methods_text(s.recipe())
    # with a standard curve the efficiency SE enters too: larger than with the same efficiencies given as exact
    s.standard_curve()
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", method="qbase")
    with_se = s.expr.set_index(["sample", "target"]).loc[("T01", "IL6"), "log2_fold_change_se"]
    exact = {g: c["efficiency_pct"] for g, c in s.curves.items()}
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", method="qbase", efficiencies=exact)
    assert with_se > s.expr.set_index(["sample", "target"]).loc[("T01", "IL6"), "log2_fold_change_se"]


def test_inter_run_calibration(tmp_path):
    rng = np.random.default_rng(7)
    for plate, shift, samples in (("p1", 0.0, ("a1", "a2")), ("p2", 1.5, ("b1", "b2"))):
        lines = ["Well Position,Sample Name,Target Name,CT"]
        k = 0
        for smp in samples + ("IRC",):
            for tgt, base in (("REF", 20.0), ("X", 25.0)):
                for rep in range(2):
                    k += 1
                    # the second run reads every Ct 1.5 cycles late (threshold set differently)
                    lines.append(f"A{k},{smp},{tgt},{base + shift + rng.normal(0, 0.03) + (0.8 if tgt == 'X' and smp == 'IRC' else 0):.3f}")
        (tmp_path / f"{plate}.csv").write_text("\n".join(lines) + "\n")
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["p1.csv", "p2.csv"], lambda n: tmp_path / n)
    assert "qpcr.multi_plate_no_irc" in _codes(s)
    raw = s.reps.set_index(["sample", "target"]).ct_mean
    assert raw[("b1", "X")] - raw[("a1", "X")] > 1.3
    s2 = qpcr.QpcrSession(ArtifactStore(tmp_path / "o2"))
    s2.load(["p1.csv", "p2.csv"], lambda n: tmp_path / n, irc_samples=["IRC"])
    cal = s2.reps.set_index(["sample", "target"]).ct_mean
    assert abs(cal[("b1", "X")] - cal[("a1", "X")]) < 0.15
    assert "IRC" not in s2.sample_names()
    assert s2.store.get("qpcr/irc/p2/X/delta").value == pytest.approx(0.75, abs=0.05)
    assert "qpcr.irc_applied" in _codes(s2)
    assert "inter-run calibrator" in qpcr.methods_text(s2.recipe())


# ------------------------------------------------------------------ review and new versions
def _review_ws(tmp_path, reviewer, melt=True):
    d = tmp_path / "data"
    info = make_quantstudio_xlsx(d, seed=11, plant=("outlier_well",), melt_plant=("primer_dimer",) if melt else ())
    ws = T.Workspace(d, tmp_path / "run")
    ws.review_handler = reviewer
    for name, args in (("qpcr_load", {}), ("qpcr_standard_curve", {}),
                       ("record_conditions", {"conditions": {s: {"treatment": g} for s, g in info["samples"].items()}}),
                       ("qpcr_reference_stability", {"genes": ["GAPDH", "ACTB", "IL6", "TNF"], "group_field": "treatment"}),
                       ("qpcr_relative_expression", {"reference_genes": REFS, "control_group": "vehicle"})):
        out, err = T.execute(ws, name, args)
        assert not err, (name, out)
    return ws, info


def test_review_qpcr_payload_and_adjust(tmp_path):
    seen = {}

    def reviewer(req):
        seen["req"] = req
        well = next(r for r in req["replicates"] if r["proposed_outlier"])["proposed_outlier"]["well"]
        return {"decision": "adjust", "exclude_wells": {well: "bubble in the well"}, "reference_genes": ["GAPDH"],
                "calibrator": {"field": "treatment", "value": "vehicle"}, "method": "qbase",
                "efficiencies": {"IL6": 95}, "comment": "drop the bubble"}
    ws, info = _review_ws(tmp_path, reviewer)
    assert "review_qpcr" in T.INTERACTIVE_TOOLS
    assert "review_qpcr" not in {s["function"]["name"] if "function" in s else s.get("name")
                                 for s in T.schemas(interactive=False)}
    out, err = T.execute(ws, "review_qpcr", {"note": "check the outlier"})
    assert not err, out
    req = seen["req"]
    assert req["kind"] == "qpcr" and json.dumps(req)               # JSON-serializable
    w0 = req["wells"][0]
    assert set(w0) == {"well", "plate", "sample", "target", "task", "ct", "detected", "quantity", "replicate_group",
                       "excluded", "flags"}
    prop = next(r for r in req["replicates"] if r["proposed_outlier"])
    assert prop["sample"] == info["outlier_sample"] and prop["target"] == "IL6" and prop["proposed_outlier"]["clear"]
    assert any("proposed outlier" in f for w in req["wells"] for f in w["flags"])
    c = next(c for c in req["melt"]["curves"] if c["well"] == "A22")
    assert len(c["temperature"]) == len(c["dfdt"]) <= 120 and c["flag"].startswith("extra peak")
    assert req["reference_stability"]["current"] == REFS and "M" in req["reference_stability"]["genorm"]
    assert req["reference_stability"]["normfinder"]["groups"] == ["LPS", "vehicle"]
    assert req["calibrator"]["field"] == "treatment" and req["calibrator"]["value"] == "vehicle"
    assert req["method"] == "livak" and req["fold_changes"]["groups"][0]["group"] in ("vehicle", "LPS")
    assert req["options"]["calibrator_fields"]["treatment"] == ["LPS", "vehicle"]
    r = json.loads(out)
    assert r["decision"] == "adjust" and not r["not_applied"], r
    s = ws.assays["qpcr"]
    assert prop["proposed_outlier"]["well"] in s.excluded_wells
    assert s.expr_params["method"] == "qbase" and s.expr_params["reference_genes"] == ["GAPDH"]
    assert s.expr_params["efficiency_source"]["IL6"] == "given"
    assert r["now"]["method"] == "qbase" and r["now"]["reference_genes"] == ["GAPDH"]
    # the outlier finding is gone from the workspace, the exclusion is recorded
    codes = {f.code for f in ws.findings.items}
    assert "qpcr.replicate_outlier" not in codes and "qpcr.wells_excluded" in codes
    assert ws.reviews[-1]["response"]["comment"] == "drop the bubble"


def test_review_calibrator_samples_and_reject(tmp_path):
    answers = iter([{"decision": "adjust", "calibrator": "C01"}, {"decision": "reject", "comment": "redo"}])
    ws, _ = _review_ws(tmp_path, lambda req: next(answers), melt=False)
    out, err = T.execute(ws, "review_qpcr", {})
    assert not err, out
    s = ws.assays["qpcr"]
    assert s.expr_params["control"] == ["C01"]
    assert s.expr.set_index(["sample", "target"]).loc[("C01", "IL6"), "fold_change"] == pytest.approx(1)
    out, err = T.execute(ws, "review_qpcr", {})
    assert json.loads(out)["decision"] == "reject"
    bad = T.Workspace(tmp_path / "data", tmp_path / "run2")
    bad.review_handler = lambda req: {"decision": "adjust", "method": "magic"}
    T.execute(bad, "qpcr_load", {})
    T.execute(bad, "qpcr_relative_expression", {"reference_genes": REFS, "control_samples": ["C01"]})
    out, err = T.execute(bad, "review_qpcr", {})
    assert err and "method must be one of" in out


def test_regate_with_qpcr_changes(tmp_path):
    from benchanalyst.revise import CHANGE_TEXT, SKIP_ON_REPLAY, change_line, regate
    assert "review_qpcr" in SKIP_ON_REPLAY and "qpcr_exclude_wells" in CHANGE_TEXT
    task = tmp_path / "plate"
    info = make_run(task, seed=11, plant=("outlier_well",))
    conditions = {s: {"treatment": g} for s, g in info["samples"].items()}

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "qpcr/IL6/group"})]
    steps = [
        [("qpcr_load", {})],
        [("qpcr_standard_curve", {})],
        [("record_conditions", {"conditions": conditions})],
        [("qpcr_relative_expression", {"reference_genes": REFS, "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": "LPS raised IL6 [[qpcr/IL6/group/LPS/fold_change]]-fold; T03 IL6: "
                               "[[qpcr/IL6/T03/fold_change]]."})],
    ]
    run = tmp_path / "run"
    meta = agent.analyze(task, run, AgentConfig(max_turns=14), client=ScriptedClient(steps))
    assert meta["finished"], meta
    s0 = ArtifactStore.load(run)
    well = next(f for f in json.loads((run / "findings.json").read_text())
                if f["code"] == "qpcr.replicate_outlier")["evidence"]["well"]
    changes = [{"kind": "qpcr_exclude_wells", "wells": {well: "pipetting error"}},
               {"kind": "qpcr_method", "method": "qbase"},
               {"kind": "qpcr_reference_genes", "genes": ["GAPDH"]},
               {"kind": "qpcr_calibrator", "field": "treatment", "value": "vehicle"}]
    m = regate(run, tmp_path / "v2", changes)
    assert m["finished"] and not m["errors"], m
    ops = json.loads((tmp_path / "v2" / "recipe.json").read_text())["assays"]["qpcr"]["ops"]
    load = next(o for o in ops if o["op"] == "load")
    rel = next(o for o in ops if o["op"] == "relative_expression")
    assert load["exclude_wells"] == {well: "pipetting error"}
    assert rel["method"] == "qbase" and rel["reference_genes"] == ["GAPDH"]
    s1 = ArtifactStore.load(tmp_path / "v2")
    assert s1.get(f"qpcr/IL6/{info['outlier_sample']}/n_wells").value == 2
    assert s0.get(f"qpcr/IL6/{info['outlier_sample']}/n_wells").value == 3
    note = (tmp_path / "v2" / "report.md").read_text()
    assert "qPCR: wells excluded" in note and "qPCR: method qbase" in note
    assert change_line({"kind": "qpcr_calibrator", "samples": ["C01"]}) == "qPCR: calibrator samples C01"
    # a change no recorded call can take is reported
    m3 = regate(run, tmp_path / "v3", [{"kind": "qpcr_efficiencies", "efficiencies": {"IL6": 90}}])
    assert m3["finished"] and not m3["errors"], m3
    rel3 = next(o for o in json.loads((tmp_path / "v3" / "recipe.json").read_text())["assays"]["qpcr"]["ops"]
                if o["op"] == "relative_expression")
    assert rel3["efficiencies"] == {"IL6": 90}


# ------------------------------------------------------------------ figures
def test_qpcr_figure_panels(tmp_path):
    from benchanalyst.figures import build
    d = tmp_path / "data"
    info = make_quantstudio_xlsx(d, seed=3, melt_plant=("primer_dimer",))
    conditions = {s: {"treatment": g} for s, g in info["samples"].items()}
    steps = [
        [("qpcr_load", {})],
        [("qpcr_standard_curve", {})],
        [("record_conditions", {"conditions": conditions})],
        [("qpcr_reference_stability", {"genes": ["GAPDH", "ACTB", "IL6", "TNF"], "group_field": "treatment"})],
        [("qpcr_relative_expression", {"reference_genes": REFS, "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        [("verify", {})],
        lambda messages: [("acknowledge", {"key": f["key"], "handling": "noted"})
                          for f in json.loads(messages[-1]["content"])["open_findings"]]
        or [("list_artifacts", {"prefix": "qpcr/IL6/group"})],
        [("finish", {"report": "IL6 rose [[qpcr/IL6/group/LPS/fold_change]]-fold."})],
    ]
    run = tmp_path / "run"
    meta = agent.analyze(d, run, AgentConfig(max_turns=14), client=ScriptedClient(steps))
    assert meta["finished"], meta
    m = build(run)
    ids = {p["id"]: p for p in m["panels"]}
    assert {"qpcr_melt_TNF", "qpcr_melt_IL6", "qpcr_reference_stability", "qpcr_IL6"} <= set(ids)
    assert "Flagged wells" in ids["qpcr_melt_TNF"]["legend"] and "extra peak" in ids["qpcr_melt_TNF"]["legend"]
    assert "geNorm ranking" in ids["qpcr_reference_stability"]["legend"]
    leg = ids["qpcr_IL6"]["legend"]
    assert "95% confidence interval" in leg and "fc_ci_low" in leg
    for p in ("qpcr_melt_TNF", "qpcr_reference_stability", "qpcr_IL6"):
        assert (run / ids[p]["files"]["png"]).stat().st_size > 3000


def test_tables_and_guess(tmp_path):
    task = tmp_path / "d"
    make_quantstudio_xlsx(task, seed=1)
    (task / "notes.csv").write_text("a,b\n1,2\n")
    ws = T.Workspace(task, tmp_path / "out")
    T.execute(ws, "qpcr_load", {})
    assert ws.assays["qpcr"].files == ["run.xlsx"]
    out, err = T.execute(ws, "qpcr_write_table", {"filename": "melt.csv", "what": "melt"})
    assert not err and "tm" in json.loads(out)["columns"]
    out, err = T.execute(ws, "qpcr_write_table", {"filename": "r.csv", "what": "reference_stability"})
    assert err and "qpcr_reference_stability first" in out
