"""Excel workbooks read like their CSV exports (qPCR, plate reader, ELISA, folder detection, read_file)."""

import csv

import openpyxl
import pytest

from benchanalyst import detect, tabular
from benchanalyst.assays import elisa, platereader, qpcr


def _xlsx(path, sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


def _csv(path, rows):
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


def _grid(vals):
    rows = [[""] + list(range(1, 13))]
    for i, r in enumerate("ABCDEFGH"):
        rows.append([r] + [vals(i, j) for j in range(12)])
    return rows


def test_rows_numbers_like_csv(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", {"S1": [["Well", "Ct"], ["A1", 25.0], ["A2", 0.1234], ["A3", None]]})
    assert tabular.rows(p)[0] == ["Well", "Ct"]
    assert tabular.rows(p)[1] == ["A1", "25"]
    assert tabular.rows(p)[2] == ["A2", "0.1234"]


def test_sheets_joined_in_order(tmp_path):
    p = _xlsx(tmp_path / "b.xlsx", {"one": [["x"]], "two": [["y"]]})
    assert tabular.rows(p) == [["x"], [], ["y"]]


def test_qpcr_export_xlsx_matches_csv(tmp_path):
    body = [["Block Type", "96-Well"], [], ["Well", "Sample Name", "Target Name", "Task", "CT"]]
    body += [[f"A{i}", f"s{i % 3}", "GAPDH" if i % 2 else "IL6", "UNKNOWN", 20 + i / 4] for i in range(1, 13)]
    body += [["B1", "NTC", "IL6", "NTC", "Undetermined"]]
    a = qpcr.read_export(_xlsx(tmp_path / "r.xlsx", {"Sample Setup": [["Experiment", "x"]], "Results": body}))
    b = qpcr.read_export(_csv(tmp_path / "r.csv", body))
    assert a.drop(columns="quantity").equals(b.drop(columns="quantity"))
    assert a.loc[a.well == "B1", "detected"].item() is False


def test_platereader_two_reads_on_two_sheets(tmp_path):
    p = _xlsx(tmp_path / "plate.xlsx", {"Read 1": _grid(lambda i, j: round(0.1 + i * 0.1 + j * 0.01, 3)),
                                        "Read 2": _grid(lambda i, j: 1000 + i * 12 + j)})
    r1 = platereader.read_plate(p, block=1)
    r2 = platereader.read_plate(p, block=2)
    assert r1["A1"] == pytest.approx(0.1) and r1["H12"] == pytest.approx(0.1 + 0.7 + 0.11)
    assert r2["B3"] == 1014


def test_elisa_grid_and_standards_xlsx(tmp_path):
    g = elisa.read_grid_or_long(_xlsx(tmp_path / "od.xlsx", {"OD": [["Plate 1"], []] + _grid(lambda i, j: 0.05 * (j + 1))}))
    assert g["C12"] == pytest.approx(0.6)
    s = elisa.read_standards(_xlsx(tmp_path / "std.xlsx", {"S": [["label", "conc"], ["S1", 1000], ["S2", 500.5]]}))
    assert s == {"S1": 1000.0, "S2": 500.5}


def test_detect_xlsx_qpcr(tmp_path):
    body = [["Well", "Sample Name", "Target Name", "Cq"]] + [[f"A{i}", "s", "GAPDH", 20.5] for i in range(1, 9)]
    r = detect.sniff(_xlsx(tmp_path / "run.xlsx", {"Results": body}))
    assert r["assay"] == "qpcr" and r["why"].startswith("Excel workbook")


def test_read_file_tool_shows_xlsx(tmp_path):
    from benchanalyst import tools as T
    d = tmp_path / "data"
    d.mkdir()
    _xlsx(d / "map.xlsx", {"Map": [["well", "sample"], ["A1", "ctrl"]]})
    ws = T.Workspace(d, tmp_path / "run")
    text, err = T.execute(ws, "read_file", {"name": "map.xlsx"})
    assert not err and "well,sample" in text and "A1,ctrl" in text
