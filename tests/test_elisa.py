import numpy as np
import pandas as pd

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.elisa import (ElisaPlate, four_pl, inverse_four_pl, read_grid_or_long,
                                       read_standards)
from benchanalyst.synth_elisa import make_plate, truth_path


def _analyze(tmp_path, plant=(), seed=0):
    d = tmp_path / f"plate_{seed}_{'_'.join(plant)}"
    make_plate(d, seed=seed, plant=plant, dilution=2)
    layout = read_grid_or_long(d / "layout.csv", "label")
    p = ElisaPlate(ArtifactStore(tmp_path / ("run_" + d.name)), "plate", read_grid_or_long(d / "plate.csv"),
                   layout, read_standards(d / "standards.csv"), {lab: 2 for lab in set(layout.values())})
    res = p.analyze()
    truth = pd.read_csv(truth_path(d))
    return res, truth, {f["code"] for f in res["findings"]}


def test_inverse_is_inverse():
    p = (0.05, 1.2, 80.0, 3.0)
    x = np.array([5.0, 50.0, 400.0])
    assert np.allclose(inverse_four_pl(four_pl(x, *p), *p), x)
    assert np.isnan(inverse_four_pl(3.5, *p))


def test_clean_plates_recover_known_concentrations(tmp_path):
    for seed in range(4):
        res, truth, codes = _analyze(tmp_path, seed=seed)
        assert res["quantified"] and res["fit"]["r2"] > 0.97
        s = pd.DataFrame(res["samples"]).merge(truth, on="sample")
        ok = s[s.status == "ok"]
        assert len(ok) >= 10
        rel = (ok.conc - ok.true_conc).abs() / ok.true_conc
        assert rel.median() < 0.10, (seed, rel.describe())
        # nothing outside the standards is ever given a number
        assert not (ok.expected_status != "ok").any()
        # everything truly out of range is flagged
        oor = s[s.expected_status != "ok"]
        assert (oor.status != "ok").all()


def test_planted_plate_problems_are_flagged(tmp_path):
    res, _, codes = _analyze(tmp_path, ("swap_standards",), seed=1)
    assert "elisa.standards_not_monotonic" in codes or "elisa.curve_unusable" in codes
    _, _, codes = _analyze(tmp_path, ("bad_replicate",), seed=1)
    assert "elisa.high_replicate_cv" in codes
    _, _, codes = _analyze(tmp_path, ("saturate",), seed=1)
    assert "elisa.saturated_wells" in codes


def test_long_format_and_standards(tmp_path):
    p = tmp_path / "long.csv"
    p.write_text("Well,OD\n" + "\n".join(f"{r}{c},{0.1 * c:.2f}" for r in "ABCDEFGH" for c in range(1, 13)))
    od = read_grid_or_long(p)
    assert len(od) == 96 and od["A3"] == 0.3
