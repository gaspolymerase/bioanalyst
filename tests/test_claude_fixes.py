"""Tool fixes from runs with Claude as the calling model (eval/claude_matrix.py, 2026-12-11): what still went wrong
with a strong model calling the tools was the tools' own."""
import json

import pandas as pd
import pytest

from benchanalyst import custom_step as cs
from benchanalyst import report as R
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore


def test_a_stored_table_is_read_by_the_name_it_was_given(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "plate.csv").write_text("x\n1\n")
    ws = T.Workspace(tmp_path / "d", tmp_path / "w")
    ws.settings = {"agent.custom_steps": "on"}
    ws.store.table("qpcr/replicates", pd.DataFrame({"ct": [20.0, 21.0, 22.0]}), "reps")
    code = ("a = read_table('table:qpcr/replicates')\nb = read_table('qpcr/replicates')\n"
            "c = read_table('qpcr__replicates.csv')\nresults['n'] = len(a) + len(b) + len(c)")
    for given in ("table:qpcr/replicates", "qpcr__replicates.csv"):
        text, err = T.execute(ws, "custom_step", {"name": "reps", "purpose": "count", "code": code, "inputs": [given]})
        assert not err, text
        assert json.loads(text)["values"]["n"] == 9


@pytest.mark.parametrize("sentence,refused", [
    ("Shown with the 95% CI of the mean.", []),
    ("Both efficiencies are within the 90–110% range.", []),
    ("Genes at FDR < 0.1 and p < 0.05 are listed.", []),
    ("The standard curve has R² > 0.98.", []),
    ("The kidney value was 5.6.", ["5.6"]),
    ("Of the cells, 95 were bad.", ["95"]),
    ("It reached 110% of control.", ["110%"]),
    ("The FDR was 0.04.", ["0.04"]),
])
def test_stated_method_constants_pass_and_results_do_not(tmp_path, sentence, refused):
    got = R.check(sentence, ArtifactStore(tmp_path))
    assert [u["text"] for u in got["unsupported"]] == refused


# ------------------------------------------------------------------ multiplex: lost decimal points in the standards
def _xponent_with_slip(tmp_path, factor=1000.0, level="Standard3", col=1, scale_col=None):
    from benchanalyst.synth_multiplex import make_plate
    d = tmp_path / "xp"
    truth = make_plate(d, seed=1, fmt="xponent")
    f = d / truth["file"]
    lines = f.read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if "Standard Expected Concentration" in l)
    for i in range(start + 1, len(lines)):
        cells = lines[i].split(",")
        if not cells[0].strip('"').startswith("Standard"):
            if cells[0].startswith('"DataType') or cells[0].startswith("DataType"):
                break
            continue
        if cells[0].strip('"') == level:
            v = float(cells[col].strip('"'))
            cells[col] = f'"{v * factor:g}"'
        if scale_col is not None:
            cells[scale_col] = f'"{float(cells[scale_col].strip(chr(34))) * 3:g}"'
        lines[i] = ",".join(cells)
    f.write_text("\n".join(lines) + "\n")
    return d, truth


def test_a_standard_that_lost_its_decimal_point_is_corrected_and_reported(tmp_path):
    from benchanalyst.assays import multiplex as M
    d, truth = _xponent_with_slip(tmp_path)
    s = M.MultiplexSession(ArtifactStore(tmp_path / "run"), resolve=lambda n: d / n)
    s.figures = False
    s.load([truth["file"]])
    p = next(iter(s.plates.values()))
    assert len(p.decimal_fixes) == 1
    fix = p.decimal_fixes[0]
    assert fix["standard"] == "Standard3" and fix["as_read"] == pytest.approx(fix["corrected"] * 1000)
    assert any(f.code == "multiplex.standard_decimal" for f in s.findings)
    df = p.df
    std = df[(df.kind == "standard") & (df.analyte == fix["analyte"])].drop_duplicates("sample")
    exp = dict(zip(std["sample"], std["expected"]))
    assert exp["Standard2"] / exp["Standard3"] == pytest.approx(exp["Standard3"] / exp["Standard4"], rel=1e-6)


def test_a_clean_plate_has_no_corrections(tmp_path):
    from benchanalyst.assays import multiplex as M
    d, truth = _xponent_with_slip(tmp_path, factor=1.0)
    s = M.MultiplexSession(ArtifactStore(tmp_path / "run"), resolve=lambda n: d / n)
    s.load([truth["file"]])
    assert next(iter(s.plates.values())).decimal_fixes == []


def test_one_serial_series_for_analytes_with_their_own_standards_is_refused(tmp_path):
    from benchanalyst.assays import multiplex as M
    d, truth = _xponent_with_slip(tmp_path, factor=1.0, scale_col=2)     # the second analyte has other standards
    s = M.MultiplexSession(ArtifactStore(tmp_path / "run"), resolve=lambda n: d / n)
    with pytest.raises(M.MultiplexError, match="its own expected concentrations"):
        s.load([truth["file"]], serial={"top": 10000, "factor": 4,
                                        "levels": [f"Standard{i}" for i in range(1, 8)]})


# ------------------------------------------------------------------ proteomics: the table's Protein IDs in the DE table
def test_the_de_table_carries_the_tables_protein_ids(tmp_path):
    from benchanalyst.assays import proteomics
    from benchanalyst.synth_proteomics import make_proteins
    from test_proteomics import _pipeline, _session
    tr = make_proteins(tmp_path / "d", fmt="maxquant", seed=1)
    s, _ = _session(tmp_path / "d", tr["files"][0], tmp_path / "run", sample_sheet="samples.csv")
    _pipeline(s)
    tab = s.table("de")
    raw = pd.read_csv(tmp_path / "d" / tr["files"][0], sep="\t")
    assert list(tab.columns[:3]) == ["feature", "protein_ids", "label"]
    assert set(tab["protein_ids"]) <= set(raw["Protein IDs"].astype(str))
    assert proteomics is not None
