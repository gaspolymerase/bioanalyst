"""What a column of an output table holds, judged from its name: identifiers (lane, replicate, sample), design values
(dose, time, concentration) or results (value, mean, ratio, p). The writers use it to decide whether a number typed by
the model can stand in a cell: a lane number or a dose the sheet names is a label; a typed result is refused.

    typed_label(sheet_text, "lane_index", 3)   -> True    (a small whole number in an identifier column)
    typed_label(sheet_text, "dose_uM", 10)     -> True    only when the sheet names 10
    typed_label(sheet_text, "ratio", 0.8)      -> False   (a result column)
    allowed_constant(sheet_text, col, "0.05")  -> None, or the reason a constant is refused in that column
"""

import math
import re

# identifier columns: their typed small whole numbers are labels (lane 3, replicate 2), not results
ID_COL = re.compile(r"(?:^|_)(?:index|idx|lane|lanes|replicate|rep|well|row|col|column|id|no|num|number|position|pos|"
                    r"order|plate|panel|figure|fig|gel|blot|membrane|animal|mouse|subject|donor|patient|sample|batch|"
                    r"run|clone|passage|day|week|timepoint|visit|cohort|group|slide|field|fov|image)(?:$|_)", re.I)
# design columns: a typed number is a label only when the sheet itself names it (a dose of 10 uM, day 7)
DESIGN_COL = re.compile(r"(?:^|_)(?:dose|doses|conc|concentration|dilution|time|times|hour|hours|h|hr|min|minutes|"
                        r"day|days|week|weeks|um|nm|mm|mg|mg_kg|ug|ng|temperature|temp)(?:$|_)", re.I)
# result words: a column carrying one of them holds results, whatever else its name says (rep_mean, lane_ratio)
RESULT_COL = re.compile(r"(?:^|_)(?:value|values|mean|median|average|avg|sd|std|sem|se|cv|ratio|fc|fold|log2fc|lfc|"
                        r"p|pval|pvalue|padj|q|fdr|intensity|density|signal|area|volume|count|counts|n|pct|percent|"
                        r"rate|auc|ic50|ec50|od|ct|cq|norm|normalized|relative|expression|result|estimate|ci|"
                        r"lower|upper|score|amplitude|over)(?:$|_)", re.I)     # over: a ratio, target_over_loading

_PLAIN_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")
NUMBER_TEXT = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?%?")
_SHEET_NUM = re.compile(r"(?<![\w.])[-+]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?(?![\w])")

# unit and scale conversions an arithmetic transform may use without the sheet naming them: percent, milli/micro/nano
# (and back), seconds-minutes-hours-days, a sign change
SCALE_FACTORS = (100, 1000, 1e6, 1e9, 0.01, 0.001, 1e-6, 1e-9, 60, 3600, 24, 1 / 60, 1 / 3600, 1 / 24, -1, 1)


def col_name(col):
    name = re.sub(r"[^A-Za-z0-9]+", "_", str(col)).strip("_")
    return re.sub(r"([a-z])([A-Z])", r"\1_\2", name)          # laneIndex -> lane_Index


def is_result_col(col):
    return bool(RESULT_COL.search(col_name(col)))


def is_number_text(s):
    return bool(NUMBER_TEXT.fullmatch(str(s).strip()))


def to_float(s):
    try:
        return float(str(s).strip().rstrip("%").replace(",", ""))
    except ValueError:
        return None


def sheet_numbers(sheet_text):
    """Every number the sheet writes, as floats (1,000 and 1e-3 included)."""
    out = set()
    for m in _SHEET_NUM.finditer(sheet_text or ""):
        v = to_float(m.group(0))
        if v is not None and math.isfinite(v):
            out.add(v)
    return out


def number_in_sheet(sheet_text, s, signless=False):
    """The number `s` written in the sheet: as the same text (6E10, 0.5) or as the same value (10 and 10.0; with
    signless, -5 when the sheet says 5)."""
    sheet = sheet_text or ""
    s = str(s).strip()
    if not s:
        return False
    num = s.rstrip("0").rstrip(".") if "." in s and "e" not in s.lower() else s
    if re.search(r"(?<![\d.])" + re.escape(num) + r"(?:\.0+)?(?![\d])", sheet):
        return True
    v = to_float(s)
    if v is None:
        return False
    nums = sheet_numbers(sheet)
    if signless:
        return any(math.isclose(abs(v), abs(x), rel_tol=1e-9, abs_tol=1e-12) for x in nums)
    return any(math.isclose(v, x, rel_tol=1e-9, abs_tol=1e-12) for x in nums)


def typed_label(sheet_text, col, v):
    """A typed number that is an identifier, not a result: a small whole number (< 10000) in an identifier column
    (lane_index, replicate, well_row, figure, ...), or a number the sheet names in a design column (dose, time, day,
    concentration). Measurement columns (value, ratio, mean, p, ...) never qualify."""
    if isinstance(v, bool) or v is None:
        return False
    s = str(v).strip()
    if not _PLAIN_NUM.fullmatch(s):
        return False
    name = col_name(col)
    if RESULT_COL.search(name):
        return False
    if ID_COL.search(name) and float(s) == int(float(s)) and abs(float(s)) < 10000:
        return True
    if DESIGN_COL.search(name):
        sheet = sheet_text or ""
        num = s.rstrip("0").rstrip(".") if "." in s else s
        return bool(re.search(r"(?<![\d.])" + re.escape(num) + r"(?:\.0+)?(?![\d])", sheet))
    return False


def allowed_constant(sheet_text, col, x):
    """None when the typed number `x` may fill every row of the column `col` (const:X, or a |map target), else the
    reason it may not: a result column never takes a typed number; another column takes a whole-number identifier or
    a number the experiment sheet names (a design value)."""
    s = str(x).strip()
    if not is_number_text(s):
        return None
    if typed_label(sheet_text, col, s):
        return None
    if is_result_col(col):
        return (f"'{col}' holds results, and {s} would be a typed result in every row; results come from stored "
                "values (cite them, or write the stored table's own column)")
    if number_in_sheet(sheet_text, s):
        return None
    return (f"{s} is neither a whole-number identifier nor a value the experiment sheet names, so '{col}' would hold "
            "a number nobody measured; write a label as text (e.g. const:batch_A) or take the column from a stored table")


def scale_factor(x):
    """True for a unit or scale conversion factor (100, 1000, 1e6, 1e9 and their reciprocals, 60, 3600, 24, -1)."""
    return any(math.isclose(x, f, rel_tol=1e-9, abs_tol=0) for f in SCALE_FACTORS)
