"""Read a table file as rows of strings, whatever the instrument wrote: CSV, TSV, semicolon-separated text, or an
Excel workbook (.xlsx/.xlsm with openpyxl; .xls needs xlrd).

A workbook's sheets are read in order and joined with an empty row between them, so a reader that looks for a
header row or for plate grids (rows A-H) finds them on any sheet, and several reads on several sheets are
several grids in file order (the plate reader's "file.xlsx#2" is the second grid). Formulas give their saved
values. Numbers come back as text the way a CSV export would write them (25.0 -> "25", 0.1234 -> "0.1234").

    rows(path, limit=None) -> [[str]]
    is_excel(path) -> bool
"""

import csv
import datetime as _dt
import math
from pathlib import Path

EXCEL = {".xlsx", ".xlsm", ".xls"}


class TableError(ValueError):
    pass


def is_excel(path):
    return Path(path).suffix.lower() in EXCEL


def _text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v).upper()
    if isinstance(v, float):
        if not math.isfinite(v):
            return ""
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return repr(v)
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.isoformat()
    return str(v).strip()


def _excel_rows(path, limit=None):
    path = Path(path)
    out = []
    if path.suffix.lower() == ".xls":
        try:
            import xlrd  # noqa: F401
        except ImportError as e:
            raise TableError(f"{path.name}: old .xls workbooks need xlrd ({e}); save it as .xlsx or CSV") from e
        import pandas as pd
        sheets = pd.read_excel(path, header=None, sheet_name=None, dtype=object)
        for k, df in enumerate(sheets.values()):
            if k and out:
                out.append([])
            out.extend([[_text(None if (isinstance(c, float) and math.isnan(c)) else c) for c in r]
                        for r in df.values.tolist()])
        return out[:limit] if limit else out
    try:
        import openpyxl
    except ImportError as e:
        raise TableError(f"{path.name}: reading Excel needs openpyxl ({e}); export it as CSV") from e
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for k, ws in enumerate(wb.worksheets):
            sheet = []
            for r in ws.iter_rows(values_only=True):
                sheet.append([_text(c) for c in r])
                if limit and len(out) + len(sheet) >= limit:
                    break
            while sheet and not any(sheet[-1]):
                sheet.pop()
            # read_only sheets pad every row to the sheet's width; drop the empty right-hand columns
            width = max((max((j + 1 for j, c in enumerate(r) if c), default=0) for r in sheet), default=0)
            sheet = [r[:width] for r in sheet]
            if not sheet:
                continue
            if out:
                out.append([])
            out.extend(sheet)
            if limit and len(out) >= limit:
                break
    finally:
        wb.close()
    return out[:limit] if limit else out


def rows(path, limit=None):
    """The file's rows as lists of stripped strings (not padded)."""
    path = Path(path)
    if is_excel(path):
        return _excel_rows(path, limit)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    if limit:
        lines = lines[:limit]
    if path.suffix.lower() == ".tsv":
        delim = "\t"
    else:
        sample = "\n".join(lines[:200])
        delim = max([",", "\t", ";"], key=sample.count)
    return [[c.strip() for c in r] for r in csv.reader(lines, delimiter=delim)]


def padded(path, limit=None):
    """rows() padded to a rectangle with empty strings."""
    rs = rows(path, limit)
    width = max((len(r) for r in rs), default=0)
    return [r + [""] * (width - len(r)) for r in rs]


def dataframe(path):
    """A table with a header row (the first non-empty row) as a DataFrame of strings."""
    import pandas as pd
    rs = [r for r in padded(path)]
    while rs and not any(rs[0]):
        rs.pop(0)
    if not rs:
        raise TableError(f"{Path(path).name} is empty")
    hdr = [h or f"column_{j + 1}" for j, h in enumerate(rs[0])]
    body = [r for r in rs[1:] if any(r)]
    return pd.DataFrame(body, columns=hdr, dtype=str)
