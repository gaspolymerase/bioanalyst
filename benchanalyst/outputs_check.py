"""Check that the output files the experiment sheet asks for exist, with the columns it names.

The model-choice runs (eval/MODELCHOICE.md) showed two of three models finishing SEA-AD analyses
without the table the sheet asked for (a per-sample table instead of one row per layer, or another
file name). Sheets name their outputs the same way ("Write `summary.csv` with columns
`layer,neun_pos_per_mm2`"), so the harness can check them before it accepts the report.
"""

import csv
import re
from pathlib import Path

FILE_RE = re.compile(r"`([^`\s/]+\.(?:csv|tsv))`", re.I)
SPAN_RE = re.compile(r"`([^`]+)`")
OUTPUT_VERB = re.compile(r"\b(write|writes|written|save|saved|output|outputs|report|export|produce|create|return)\b",
                         re.I)


def is_file_name(name):
    """A name a file can have, not a pattern or a part of one: `_reads.csv` ("the file prefix without `luc_` and
    `_reads.csv`"), `*_map.csv` and `<plate>.csv` describe input files and are never outputs."""
    return name[:1].isalnum() and not re.search(r"[*?<>{}\[\]]", name)


def required_outputs(sheet_text, input_names=()):
    """{file name: [column, ...]} the sheet asks to be written ([] when it names no columns).
    A file counts when an output verb comes shortly before it in the same sentence; files that are
    already inputs (input_names), and file-name patterns or parts (is_file_name), never count."""
    text = sheet_text or ""
    inputs = {n.lower() for n in input_names}
    out = {}
    hits = list(FILE_RE.finditer(text))
    for i, m in enumerate(hits):
        name = m.group(1)
        if name.lower() in inputs or not is_file_name(name):
            continue
        before = re.split(r"[.!?]\s|\n\s*\n|\n\s*\d+\.\s", text[max(0, m.start() - 160):m.start()])[-1]
        if not OUTPUT_VERB.search(before):
            continue
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        tail = text[m.end():min(end, m.end() + 300)]
        cols = []
        k = re.search(r"\bcolumns?\b", tail, re.I)
        if k:
            span = SPAN_RE.search(tail, k.end())
            if span:
                cols = [c.strip() for c in span.group(1).split(",") if c.strip()]
        if name not in out or (cols and not out[name]):
            out[name] = cols
    return out


def header_of(path):
    p = Path(path)
    with open(p, newline="") as f:
        first = f.readline()
    delim = "\t" if p.suffix.lower() == ".tsv" else ","
    return [c.strip().strip('"') for c in next(csv.reader([first], delimiter=delim))] if first else []


def _tokens(name):
    return set(t for t in re.split(r"[^a-z0-9]+", str(name).lower()) if t)


SYNONYMS = {   # sheet column -> table columns that usually hold it under another name
    "donor_id": ["donor", "sample", "subject", "sample_id", "patient"],
    "sample": ["sample_id", "donor_id", "donor", "subject", "well"],
    "subject": ["sample", "donor_id", "donor", "patient"],
    "cell_id": ["obs_name", "barcode", "cell"],
    "layer": ["region", "analysis_region"],
}


def suggest_columns(path, missing, prefer_pooled=False):
    """{missing column: existing column} for the columns a table most likely holds under another name: an existing
    header that contains every word of the missing name (neun_pos_per_mm2 <- neun_pos_density_per_mm2, preferring the
    shortest and never a spread column like *_sd; with prefer_pooled, when the sheet asks to pool images, the
    *_pooled column if there is one), else a column whose values name it (layer <- sample whose values are Layer1,
    Layer2, ...)."""
    import pandas as pd
    try:
        d = pd.read_csv(path, sep="\t" if Path(path).suffix.lower() == ".tsv" else ",", nrows=200)
    except Exception:  # noqa: BLE001 - a hint only
        return {}
    out, used = {}, set()
    spread = re.compile(r"_(sd|se|sem|cv|ci\w*|low|high|min|max)$", re.I)
    for m in missing:
        want = _tokens(m)
        cands = [c for c in d.columns if c not in used and want and want <= _tokens(c) and not spread.search(str(c))]
        syn = [c for want_c in SYNONYMS.get(str(m).lower(), []) for c in d.columns
               if str(c).lower() == want_c and c not in used]
        pooled = [c for c in cands if str(c).lower().endswith("_pooled")] if prefer_pooled else []
        if pooled:
            best = min(pooled, key=lambda c: len(_tokens(c)))
        elif cands:
            best = min(cands, key=lambda c: len(_tokens(c)))
        elif syn:
            best = syn[0]
        else:
            word = str(m).lower()
            best = next((c for c in d.columns if c not in used and not pd.api.types.is_numeric_dtype(d[c]) and len(d)
                         and d[c].astype(str).str.lower().str.contains(word, regex=False).all()), None)
        if best is not None:
            out[m] = str(best)
            used.add(best)
    return out


def check(sheet_text, out_dir, data_dir=None):
    """Problems with the requested outputs: [{"file", "problem", "missing_columns", "suggested_columns"}]."""
    problems = []
    from .datafiles import data_files    # an earlier analysis's summary.csv (BenchAnalyst/) is not an input
    inputs = [p.name for p in data_files(data_dir)] if data_dir else []
    for name, cols in required_outputs(sheet_text, inputs).items():
        p = Path(out_dir) / name
        if not p.exists():
            problems.append({"file": name, "problem": "not written", "missing_columns": cols})
            continue
        if cols:
            have = {c.lower() for c in header_of(p)}
            missing = [c for c in cols if c.lower() not in have]
            if missing:
                problems.append({"file": name, "problem": f"columns are {header_of(p)}",
                                 "missing_columns": missing, "wanted_columns": cols,
                                 "suggested_columns": suggest_columns(
                                     p, missing, prefer_pooled=bool(re.search(r"\bpool", sheet_text or "", re.I)))})
    return problems
