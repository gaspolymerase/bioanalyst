"""Closing the ways a typed number could reach an output: the writers' column transforms (tablecols.check_constants:
typed constants, |map of numbers, arithmetic constants), custom steps that type their results (custom_lint: the static
check and the perturbed-input re-run), and the report's note on numbers matched only to tool output."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from benchanalyst import colkinds
from benchanalyst import custom_lint as CL
from benchanalyst import report as report_mod
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.tablecols import CONTEXT, ColumnError, select_columns

sys.path.insert(0, str(Path(__file__).parent))
from custom_scripts import MITO_CODE  # noqa: E402


def _df():
    return pd.DataFrame({"sample": ["a", "b"], "frac": [0.25, 0.5], "conc": [1200.0, 3400.0], "dct": [2.0, 3.0]})


@pytest.fixture
def ctx(tmp_path):
    store = ArtifactStore(tmp_path / "run")
    store.number("elisa/p1/dilution", 4.0)
    c = SimpleNamespace(sheet_text="Dose 2.5 mg/kg. Normalised value = 7 - dCt. Strain 23.", store=store)
    tok = CONTEXT.set(c)
    yield c
    CONTEXT.reset(tok)


def _cols(spec):
    return select_columns(_df(), [], spec)


# ------------------------------------------------------------------ tablecols
def test_typed_constants_cannot_fill_result_columns(ctx):
    with pytest.raises(ColumnError, match="holds results"):
        _cols(["sample", {"p_value": "const:0.03"}])
    with pytest.raises(ColumnError, match="holds results"):
        _cols([{"mean": "const:7"}])                       # a result column, even with a number the sheet names
    with pytest.raises(ColumnError, match="neither a whole-number identifier"):
        _cols([{"strain_code": "const:41.7"}])
    out = _cols(["sample", {"lane": "const:3"}, {"dose_mg_kg": "const:2.5"}, {"strain": "const:23"},
                 {"label": "const:FNN23"}])
    assert out["lane"].tolist() == ["3", "3"] and out["dose_mg_kg"].tolist() == ["2.5", "2.5"]


def test_map_relabels_but_never_changes_a_number(ctx):
    with pytest.raises(ColumnError, match="cannot change a number"):
        _cols([{"x": "dct|map:2=5"}])
    with pytest.raises(ColumnError, match="typed number"):
        _cols([{"ratio": "sample|map:a=0.8;b=1.2"}])
    assert _cols([{"d": "dct|map:2=low;3=high"}])["d"].tolist() == ["low", "high"]


def test_map_of_numbers_is_refused_outside_a_tool_too():
    with pytest.raises(ColumnError, match="cannot change a number"):
        select_columns(_df(), [], [{"x": "dct|map:2=5"}])


def test_arithmetic_constants_are_unit_factors_sheet_values_or_stored(ctx):
    out = _cols([{"pct": "frac|mul:100"}, {"ng": "conc|div:1000"}, {"ug": "conc|mul:1e-6"}, {"h": "conc|div:3600"},
                 {"neg": "dct|mul:-1"}, {"norm": "dct|neg|add:7"}, {"n2": "dct|add:-7"}, {"d": "frac|mul:2.5"},
                 {"undil": "conc|mul:[[elisa/p1/dilution]]"}])
    assert out["pct"].tolist() == [25.0, 50.0] and out["norm"].tolist() == [5.0, 4.0]
    assert out["n2"].tolist() == [-5.0, -4.0] and out["undil"].tolist() == [4800.0, 13600.0]
    for bad, why in (("frac|mul:1.37", "unit or scale factor"), ("dct|add:12", "number the experiment sheet names"),
                     ("dct|add:100", "number the experiment sheet names"), ("conc|div:3", "unit or scale factor")):
        with pytest.raises(ColumnError, match=why):
            _cols([{"x": bad}])
    with pytest.raises(ColumnError, match="not a stored number"):
        _cols([{"x": "conc|mul:[[elisa/p1/nothing]]"}])


def test_outside_a_tool_only_the_map_rule_applies():
    out = select_columns(_df(), [], [{"x": "dct|add:12"}, {"p": "const:0.03"}])
    assert out["x"].tolist() == [14.0, 15.0]
    with pytest.raises(ColumnError, match="inside a tool call"):
        select_columns(_df(), [], [{"x": "dct|add:[[a/b]]"}])


def test_colkinds_keeps_the_old_names_in_tools():
    ws = SimpleNamespace(sheet_text="dose 10 uM")
    assert T._typed_label(ws, "lane_index", 3) and T._typed_label(ws, "dose_uM", 10)
    assert not T._typed_label(ws, "ratio", 0.8) and not T._typed_label(ws, "dose_uM", 11)
    assert T._RESULT_COL is colkinds.RESULT_COL


def test_writers_enforce_the_rules_through_execute(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "experiment.md").write_text("Report the fraction as percent.\n")
    ws = T.Workspace(data, tmp_path / "run")
    ws.sheet_text = (data / "experiment.md").read_text()
    ws.store.number("stats/x/fraction", 0.42)
    rows = [{"group": "treated", "fraction": "[[stats/x/fraction]]"}]
    text, err = T.execute(ws, "write_values_csv", {"filename": "a.csv", "rows": rows,
                                                   "columns": ["group", {"pct": "fraction|mul:1.9"}]})
    assert err and "unit or scale factor" in text
    text, err = T.execute(ws, "write_values_csv", {"filename": "a.csv", "rows": rows,
                                                   "columns": ["group", {"pct": "fraction|mul:100"},
                                                               {"p": "const:0.01"}]})
    assert err and "holds results" in text
    text, err = T.execute(ws, "write_values_csv", {"filename": "a.csv", "rows": rows,
                                                   "columns": ["group", {"pct": "fraction|mul:100"}]})
    assert not err, text
    assert pd.read_csv(ws.out_dir / "a.csv")["pct"].tolist() == [42.0]
    assert CONTEXT.get() is None                         # the tool call's context does not leak


# ------------------------------------------------------------------ custom steps: the static check
TYPED = {
    "direct": "results['p'] = 0.03",
    "via a name": "p = 0.03\nresults['p'] = p",
    "a table": "g = read_table('a.csv')['g']\nresults['t'] = pd.DataFrame({'g': g, 'v': [1.2, 3.4, 5.6]})",
    "an array": "results['x'] = np.array([1.1, 2.2, 3.3, 4.4])",
    "update": "results.update({'a': 0.1, 'b': 0.2})",
    "parsed text": "results['p'] = float('0.03')",
    "item by item": "out = {}\nout['a'] = 0.5\nresults['o'] = out",
    "returned": "return {'p': 0.01}",
    "rounded table": "t = pd.DataFrame({'v': [0.11, 0.22, 0.33]})\nresults['t'] = t.round(2)",
}
COMPUTED = {
    "a recorded parameter": "results['alpha'] = 0.05",
    "parameters in a computation": "df = read_table('a.csv')\nresults['q'] = np.percentile(df['v'], [25, 50, 75]).tolist()\n"
                                   "results['n'] = len(df)\nresults['hi'] = float((df['v'] > 1.96).mean())",
    "an initial value": "x = 0\nfor v in read_table('a.csv')['v']:\n    x += v\nresults['s'] = x",
    "overwritten": "p = 1.0\np = stats.ttest_ind([1, 2, 3], [2, 3, 4]).pvalue\nresults['p'] = p",
    "nan": "results['p'] = float('nan')",
    "the mito stress step": MITO_CODE,
}


@pytest.mark.parametrize("name", list(TYPED))
def test_typed_results_are_found(name):
    hits = CL.hardcoded_values(TYPED[name])
    assert hits and all(h["numbers"] >= 1 for h in hits), name


@pytest.mark.parametrize("name", list(COMPUTED))
def test_computed_results_are_not_flagged(name):
    assert CL.hardcoded_values(COMPUTED[name]) == [], name


def test_hardcoded_finding_names_the_lines():
    f = CL.hardcoded_finding("s", "df = read_table('a.csv')\nresults['n'] = len(df)\nresults['p'] = 0.03\n")
    assert f.code == "custom.hardcoded_values" and f.severity == "warn" and f.samples == ["s"]
    assert "line 3: results['p'] = 0.03" in f.message and f.evidence["lines"][0]["line"] == 3
    assert CL.hardcoded_finding("s", "results['n'] = len(read_table('a.csv'))") is None


# ------------------------------------------------------------------ custom steps in a run
@pytest.fixture
def step_ws(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "data.csv").write_text("well,group,ocr\nA01,ctrl,10.5\nA02,ctrl,12.25\nB01,ko,7.75\nB02,ko,6.4\n")
    ws = T.Workspace(d, tmp_path / "run")
    ws.settings = {"agent.custom_steps": "on"}
    return ws


def _step(ws, name, code):
    text, err = T.execute(ws, "custom_step", {"name": name, "purpose": "test step", "code": code,
                                              "inputs": ["data.csv"]})
    assert not err, text
    return {f.code for f in ws.findings.items if f.samples == [name]}


def test_custom_step_typed_results_raise_a_finding_that_a_fix_clears(step_ws):
    ws = step_ws
    codes = _step(ws, "typed", "df = read_table('data.csv')\nresults['mean_ocr'] = 9.81\n")
    assert "custom.hardcoded_values" in codes
    codes = _step(ws, "typed", "df = read_table('data.csv')\nresults['mean_ocr'] = float(df['ocr'].mean())\n")
    assert not codes & set(CL_CODES)


CL_CODES = ("custom.hardcoded_values", "custom.output_independent_of_inputs")


def test_custom_step_whose_numbers_ignore_the_data_is_flagged(step_ws):
    ws = step_ws
    codes = _step(ws, "blind", "df = read_table('data.csv')\nresults['score'] = len(df) / 7\n")
    assert "custom.output_independent_of_inputs" in codes and "custom.hardcoded_values" not in codes
    f = next(f for f in ws.findings.items if f.code == "custom.output_independent_of_inputs")
    assert f.severity == "warn" and f.evidence["perturbed_inputs"] == ["data.csv"]
    codes = _step(ws, "seeing", "df = read_table('data.csv')\nresults['m'] = df.groupby('group')['ocr'].mean().to_dict()\n")
    assert not codes & set(CL_CODES)


def test_counts_only_are_not_called_independent(step_ws):
    codes = _step(step_ws, "counts", "df = read_table('data.csv')\nresults['n'] = len(df)\n")
    assert not codes & set(CL_CODES)


# ------------------------------------------------------------------ the report
def test_numbers_matched_only_to_tool_output_are_listed(tmp_path):
    store = ArtifactStore(tmp_path)
    store.number("a/b", 1.234)
    chk = report_mod.check("Cited [[a/b]]; the tool printed 39.71 and 39.71 again.", store, "", {"39.71"})
    note = report_mod.tool_output_note(chk)
    assert "## Numbers matched to tool output only" in note and note.count("`39.71`") == 1
    assert report_mod.tool_output_note(report_mod.check("Only [[a/b]].", store)) == ""
