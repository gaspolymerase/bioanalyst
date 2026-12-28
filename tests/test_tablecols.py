import pandas as pd
import pytest

from benchanalyst.tablecols import ColumnError, select_columns


def df():
    return pd.DataFrame({"analyte": ["IL6", "IL6"], "sample": ["S1", "S2"], "wells": ["A3;A4", "B3, B4"],
                         "conc": [1.23456, None], "feature": ["g1", "g2"]})


def test_default_fields_in_order():
    assert list(select_columns(df(), ["sample", "analyte", "missing"]).columns) == ["sample", "analyte"]


def test_rename_first_const_round_alias_case():
    out = select_columns(df(), [], [{"well": "wells|first"}, "SAMPLE", {"c": "conc|round:2"}, {"strain": "const:FNN23"},
                                    "gene", {"n": "wells|count"}], aliases={"gene": "feature"})
    assert list(out.columns) == ["well", "SAMPLE", "c", "strain", "gene", "n"]
    assert out["well"].tolist() == ["A3", "B3"]
    assert out["c"].iloc[0] == 1.23 and pd.isna(out["c"].iloc[1])
    assert out["strain"].tolist() == ["FNN23", "FNN23"] and out["gene"].tolist() == ["g1", "g2"]
    assert out["n"].tolist() == [2, 2]


def test_unknown_field_message_shows_syntax():
    with pytest.raises(ColumnError) as e:
        select_columns(df(), [], ["nope"], what="long")
    assert "nope" in str(e.value) and "sheet_name" in str(e.value) and "|first" in str(e.value)


def test_unknown_transform():
    with pytest.raises(ColumnError):
        select_columns(df(), [], ["wells|mean"])
