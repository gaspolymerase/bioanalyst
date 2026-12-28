"""Methods text and gate revision for the density and control-tube gates added after eval/RECENT-PAPERS-EVAL.md."""
import pytest

from benchanalyst import methods, revise


def _rec():
    return {"ops": [
        {"op": "gate_2d", "name": "singlets", "parent": "root", "x": "SSC-H", "y": "SSC-W", "density": 0.97},
        {"op": "gate", "name": "APC+", "parent": "singlets",
         "rules": [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "FMO APCDD1", "k": 3}]},
        {"op": "gate", "name": "hi", "parent": "singlets",
         "rules": [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "FMO", "percentile": 99.5}]},
    ]}


def test_flow_text_density_and_control_cutoff():
    txt = methods.flow_text(_rec(), [], {})
    assert "densest 97% of events" in txt
    assert "mean + 3 SD of APC-A in FMO APCDD1" in txt
    assert "99.5th percentile of APC-A in FMO" in txt


def test_redraw_density_gate_for_all_samples_drops_density():
    args = {"name": "singlets", "x": "SSC-H", "y": "SSC-W", "density": 0.97}
    out = revise.apply_shape_change(args, {"gate": "singlets", "rectangle": [[0, 0], [10, 10]]})
    assert "density" not in out and out["rectangle"] == [[0, 0], [10, 10]]


def test_redraw_density_gate_per_sample_refused():
    args = {"name": "singlets", "x": "SSC-H", "y": "SSC-W", "density": 0.97}
    with pytest.raises(ValueError):
        revise.apply_shape_change(args, {"gate": "singlets", "polygon": {"s1": [[0, 0], [1, 0], [1, 1]]}})



def test_proteomics_quantile_normalization_option():
    from benchanalyst.assays import proteomics
    assert "quantile" in proteomics.NORMALIZE
    txt = proteomics.methods_text({"ops": [{"op": "process", "normalization": "quantile"}]})
    txt = txt if isinstance(txt, str) else " ".join(txt)
    assert "quantile-normalized" in txt


def test_edger_ql_settings_and_citation():
    from benchanalyst import methods, settings
    st = next(x for x in settings.SCHEMA if x.key == "bulkrna.de_method")
    assert "edger_ql" in st.choices
    assert "edger_ql" in methods.REFERENCES
