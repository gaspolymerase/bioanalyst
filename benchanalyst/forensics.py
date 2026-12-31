"""Checks on the uploaded data itself: signs that numbers or images were copied, altered or made up before upload.

Everything else in BenchAnalyst traces results back to the input files. These screens look at the input files
themselves. They are deterministic and cheap, and they raise findings worth a look, never accusations: a message
says what was seen and asks the scientist to check it ("check whether ..."). Severity is warn at most, info when the
evidence is weak.

Tables (CSV/TSV/TXT/XLSX):
- forensics.duplicate_rows: two records with different labels carry the same numbers.
- forensics.duplicate_columns: two columns of measured values are identical (in one file or across files).
- forensics.copied_block: a run of identical values appears twice (copy-paste inside a column, or between files).
- forensics.plate_block_copied: wells of a plate grid repeat elsewhere on the plate or on another plate.
- forensics.terminal_digits: the last digits of measured values are far from uniform (only with many values of
  three or more significant digits; integers, counts and instruments that round to a step are skipped).
- forensics.replicates_too_similar: a replicate set agrees more closely than the spread of the other sets makes
  plausible (identical to all printed digits, for example).
- forensics.constant_substitution: many cells hold one small value, the column minimum (non-detects replaced by a
  constant such as LLOQ/2).
- forensics.grim_inconsistent: a mean of whole-number data cannot come from the n given (GRIM test).

Images (TIFF/PNG/JPG):
- forensics.duplicate_image: pixel-identical images under different names (byte copies are intake.duplicate_file).
- forensics.near_duplicate_image: the same image after re-saving, rescaling of intensities, flips or rotation, or
  saved at a lower bit depth (compared after matching the two images' intensity distributions).
- forensics.copy_move: a region of an image repeats elsewhere in the same image (16x16 window keys that tolerate a
  brightness change; and, at full resolution, windows with the same exact pixel values, which finds copies in
  low-texture images such as the background noise of a nearly empty field).
- forensics.region_shared: a region of one image repeats in another image (the same two ways).
- forensics.tile_overlap (info): two images share the strip where their frames overlap at facing borders, at one
  offset: neighbouring tiles of one scan (stitching overlap), not a copy.

Images of one field (file names equal except a channel token: ch1, _c0, _w1, C=1, DAPI/GFP, Yokogawa A01Z01C01; or a
plane/frame token: _z03, Opera p02, _t001) show the same cells, so their fine-grain texture correlates like a
re-saved copy's (r up to 0.97 between Cell Painting channels, 0.99 between neighbouring frames); no correlation
floor separates them from re-saves (eval/forensics_bench), so they are compared for identical pixels only.

    scan(data_dir, files=None, sheet_text="") -> [Finding]
    scan_ws(ws) -> [Finding]      cached on the workspace while the files are unchanged (preflight and verify)

The thresholds were set on the outputs of the synthetic data generators (benchanalyst/synth_*) and the repo's test
data, which raise nothing, and checked against planted copies (tests/test_forensics.py). False alarms on public real
data and detection of fabrications planted into it are measured in eval/forensics_bench/.
"""

import hashlib
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from .findings import DATA_QUALITY, Finding

TABLE_SUFFIXES = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls"}
IMAGE_SUFFIXES = {".tif", ".tiff", ".png", ".jpg", ".jpeg"}
MAX_TABLE_BYTES = 200_000_000
MAX_CELLS = 2_000_000             # per file; longer tables are checked on their first rows
MAX_IMAGE_BYTES = 400_000_000
MAX_IMAGES_HASH = 300             # near-duplicate check
MAX_IMAGES_REGIONS = 40           # copy-move / shared-region check
IMAGE_SIDE = 384                  # images are reduced to at most this many pixels a side for the region check
COPY_MOVE_SIDE = 1024             # copy-move inside an image is checked at up to this size
KEEP_SIDE = 768                   # ... and kept in memory at most this size (full resolution is re-read to confirm)
TIME_BUDGET_S = 90.0              # image checks stop after this (tables are fast)
COPY_MOVE_BUDGET_S = 40.0         # copy-move inside images: all phases for the first half, then one, then none

# tables
MIN_INFO_RUN = 15.0               # significant digits (of uncommon values) a copied run must carry
MIN_INFO_ROW = 12.0               # ... a duplicated record
MIN_INFO_PLATE = 12.0             # ... a copied block of wells
MIN_RUN = 3                       # cells
TERMINAL_MIN_N = 300
TERMINAL_P_INFO = 1e-5
TERMINAL_P_WARN = 1e-9
TERMINAL_W_WARN = 0.2
REPLICATE_P_INFO = 5e-3           # chance (after multiplying by the number of sets) of a set this tight
REPLICATE_P_WARN = 1e-5
REPLICATE_P_TIGHT = 1e-6          # a set with some spread, but far less than its neighbours
REPLICATE_NEIGHBOURS = 8          # sets nearest in magnitude that give the expected CV
CONSTANT_MIN = 6
CONSTANT_FRAC = 0.10
CONSTANT_GAP = 1.5                # the next measured value at least this many times the constant (LLOQ/2 leaves a gap)
CONSTANT_BIG = 0.20               # ... or the constant fills this share of the column

# images
PHASH_MAX_BITS = 10
NEAR_DUP_RESID_R = 0.5
BLOCK = 16
REGION_MIN_PAIRS = 24
REGION_RESID_R = 0.6
REGION_NOISE_FRAC = 0.5           # matched windows must agree to within this fraction of the image's noise
CROSS_PHASE_KEYSETS = 96          # between images: keysets at all reduction phases, up to this many in all
TILE_MIN_SHIFT = 0.1              # ... and frames shifted by at least this share of a side (less: the same field)
EXACT_MAX_PIXELS = 6_000_000      # exact copies (same pixel values) are looked for at full resolution up to this size
EXACT_CHANGE = 0.5                # ... in windows whose pixels change between at least this share of neighbours
EXACT_SAMPLE_SAME = 4             # ... inside one image: windows whose hash is 0 mod this are kept (the same choice for
EXACT_MIN_WINDOWS = 3             #     the same content), and this many must agree on one offset (a 24 px copy: ~20)
EXACT_SAMPLE = 16                 # ... between images: the same with 1 in 16 windows,
EXACT_MIN_SHARED = 2              #     and this many on one offset (a 24 px copy: ~5)
TILE_MATCH = 0.9                  # share of the textured patches of two frames' overlap strip that must match: tiles

CODES = ("forensics.duplicate_rows", "forensics.duplicate_columns", "forensics.copied_block",
         "forensics.plate_block_copied", "forensics.terminal_digits", "forensics.replicates_too_similar",
         "forensics.constant_substitution", "forensics.grim_inconsistent", "forensics.duplicate_image",
         "forensics.near_duplicate_image", "forensics.copy_move", "forensics.region_shared",
         "forensics.tile_overlap")

# warn-level findings about the data files are data-quality findings: acknowledged and named in the report
DATA_QUALITY.update({
    "forensics.duplicate_rows": ("duplicate", "identical", "same numbers", "same values", "copied", "copy"),
    "forensics.duplicate_columns": ("duplicate", "identical", "same values", "copied", "copy"),
    "forensics.copied_block": ("duplicate", "identical", "repeated", "copied", "copy", "same values"),
    "forensics.plate_block_copied": ("duplicate", "identical", "repeated", "copied", "copy", "same values"),
    "forensics.terminal_digits": ("digit", "terminal", "rounding", "uniform"),
    "forensics.replicates_too_similar": ("replicate", "identical", "too similar", "variance", "spread"),
    "forensics.constant_substitution": ("constant", "detection limit", "lloq", "non-detect", "substitut",
                                        "below the"),
    "forensics.grim_inconsistent": ("grim", "mean", "inconsistent", "not possible", "impossible"),
    "forensics.duplicate_image": ("duplicate", "identical", "same image", "copy"),
    "forensics.near_duplicate_image": ("duplicate", "same image", "copy", "flipped", "rotated", "re-saved"),
    "forensics.copy_move": ("copied", "copy", "repeated", "duplicated region", "same region", "cloned"),
    "forensics.region_shared": ("copied", "copy", "shared", "same region", "duplicated region", "overlap"),
})

NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
WELL_RE = re.compile(r"^([A-Pa-p])0?(\d{1,2})$")
# columns whose values are identifiers, design values or annotation: equal across files and records by design
SKIP_HEADER = re.compile(
    r"(?:^|[_\W])(?:index|idx|well|wells|row|col|column|id|ids|no|num|number|position|pos|location|order|plate|lane|"
    r"replicate|rep|sample|batch|run|animal|mouse|subject|donor|patient|day|days|week|weeks|time|times|hour|hours|"
    r"h|hr|min|minute|minutes|sec|seconds|s|cycle|cycles|temperature|temp|wavelength|nm|frame|slice|z|dose|doses|"
    r"conc|concentration|dilution|exp|expected|nominal|start|end|length|strand|chr|chrom|chromosome|bp|kda|mw|"
    r"mass|ladder|standard|std|x|y|measurement|read|kinetic|peptides|razor|unique|tissue|channel|bin|label)"
    r"(?:$|[_\W\d])", re.I)
REPLICATE_KEY = re.compile(r"sample|specimen|description|content|target|animal|subject|donor|patient|mouse|"
                           r"condition|treatment|group|type", re.I)
COUNT_WORDS = re.compile(r"count|score|number|colon|pups|litter|foci|plaque|events|errors|correct|items|likert|"
                         r"rating|cells|nuclei|offspring|eggs|larvae|embryos", re.I)


# ------------------------------------------------------------------ cells
def _num(text):
    t = text.strip()
    if not t or len(t) > 40 or not NUM_RE.fullmatch(t):
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def sig_digits(text):
    """Significant digits as printed: 0.061 -> 2, 2.010 -> 4, 60639 -> 5, 500 -> 1 (trailing zeros of a whole number
    are not counted), 1.5e-3 -> 2."""
    t = text.strip().lstrip("+-").split("e")[0].split("E")[0]
    if "." in t:
        digits = t.replace(".", "").lstrip("0")
        return max(1, len(digits))
    digits = t.lstrip("0").rstrip("0")
    return max(1, len(digits))


def decimals(text):
    t = text.strip().split("e")[0].split("E")[0]
    return len(t.split(".", 1)[1]) if "." in t else 0


def _is_integer_text(text):
    t = text.strip()
    return "." not in t and "e" not in t.lower()


def _progression(vals):
    """Arithmetic or geometric (within 1 %, allowing for printed rounding): a design series, not measurements."""
    if len(vals) < 3:
        return False
    d = np.diff(vals)
    md = float(np.median(d))
    if md != 0 and np.all(np.abs(d - md) <= 0.01 * abs(md) + 1e-12):
        return True
    v = np.asarray(vals, dtype=float)
    if np.all(v > 0) or np.all(v < 0):
        r = v[1:] / v[:-1]
        mr = float(np.median(r))
        if mr != 1 and np.all(np.abs(r - mr) <= 0.01 * abs(mr)):
            return True
    return False


def _well(r, c):
    return f"{chr(65 + r)}{c + 1}"


# ------------------------------------------------------------------ table structure
class Column:
    """One column of a table block: header, row numbers (0-based in the file) and cell texts."""

    def __init__(self, file, header, col, section=None):
        self.file, self.header, self.col = file, header, col
        self.section = section     # the export section the column sits in ("DataType: Mean"), or None
        self.rows, self.texts, self.vals = [], [], []

    def numeric(self):
        return [(r, t, v) for r, t, v in zip(self.rows, self.texts, self.vals) if v is not None]


class Block:
    """A header row and the rows under it."""

    def __init__(self, file, header_row, headers):
        self.file, self.header_row, self.headers = file, header_row, headers
        self.rows = []          # (file row, [cells])


class Plate:
    """A plate grid: rows lettered A, B, ... and numbered columns."""

    def __init__(self, file, top, left, cells, numeric):
        self.file, self.top, self.left = file, top, left
        self.cells = cells          # [[text]] nrows x ncols
        self.numeric = numeric      # True: values; False: a layout of labels
        self.idx = 0

    @property
    def shape(self):
        return len(self.cells), max((len(r) for r in self.cells), default=0)

    def name(self, n_in_file):
        return self.file if n_in_file == 1 else f"{self.file} (plate {self.idx + 1})"


class Table:
    def __init__(self, name, grid, truncated=False):
        self.name, self.grid, self.truncated = name, grid, truncated
        self.blocks: list[Block] = []
        self.plates: list[Plate] = []
        self.columns: list[Column] = []


def _read_grid(path):
    from . import tabular
    rs = tabular.rows(path)
    out, cells, truncated = [], 0, False
    for r in rs:
        cells += len(r)
        if cells > MAX_CELLS:
            truncated = True
            break
        out.append(r)
    return out, truncated


def _plate_rows(grid):
    """(start row, n rows, left col) of runs of rows lettered A, B, C, ... in one column."""
    out = []
    i = 0
    while i < len(grid):
        row = grid[i]
        left = next((j for j, c in enumerate(row) if c.strip()), None)
        if left is not None and row[left].strip() == "A" and len(row) > left + 3:
            n = 1
            while i + n < len(grid):
                nxt = grid[i + n]
                if len(nxt) > left and nxt[left].strip() == chr(65 + n) and \
                        not any(c.strip() for c in nxt[:left]):
                    n += 1
                else:
                    break
            if n >= 3:
                out.append((i, n, left))
                i += n
                continue
        i += 1
    return out


SECTION_MARK = re.compile(r"^[A-Za-z][\w %/()-]{0,40}:$")


def _section_above(grid, i):
    """The section a header row opens in a multi-section instrument export: a marker row such as "DataType:","Mean"
    (a label ending in ':' and one value) within the 3 rows above the header. None for ordinary tables."""
    for k in range(i - 1, max(-1, i - 4), -1):
        filled = [c.strip() for c in grid[k] if c.strip()]
        if len(filled) == 2 and SECTION_MARK.match(filled[0]):
            return f"{filled[0]} {filled[1]}"
        if len(filled) > 2:
            return None
    return None


def _parse_table(name, grid, truncated):
    t = Table(name, grid, truncated)
    used = set()
    for top, n, left in _plate_rows(grid):
        width = max(len(grid[top + k]) for k in range(n)) - left - 1
        cells = [[(grid[top + k][left + 1 + j].strip() if left + 1 + j < len(grid[top + k]) else "")
                  for j in range(width)] for k in range(n)]
        while cells and width and not any(r[width - 1] for r in cells):
            width -= 1
            cells = [r[:width] for r in cells]
        filled = [c for r in cells for c in r if c]
        if width < 3 or len(filled) < 6:
            continue
        nums = sum(_num(c) is not None for c in filled)
        p = Plate(name, top, left, cells, numeric=nums >= 0.6 * len(filled))
        p.idx = len(t.plates)
        t.plates.append(p)
        used.update(range(top, top + n))
        if top > 0:
            used.add(top - 1)           # the 1..12 header
    # header tables
    i = 0
    while i < len(grid):
        if i in used:
            i += 1
            continue
        row = grid[i]
        filled = [c for c in row if c.strip()]
        nxt = grid[i + 1] if i + 1 < len(grid) else []
        if len(filled) >= 2 and sum(_num(c) is None for c in filled) >= 0.6 * len(filled) and \
                any(_num(c) is not None for c in nxt) and (i + 1) not in used:
            b = Block(name, i, [c.strip() for c in row])
            b.section = _section_above(grid, i)
            j = i + 1
            while j < len(grid) and j not in used:
                r = grid[j]
                nf = sum(1 for c in r if c.strip())
                if nf == 0 or nf < max(1, len(filled) // 2):
                    break
                b.rows.append((j, r))
                j += 1
            if len(b.rows) >= 2:
                t.blocks.append(b)
                i = j
                continue
        i += 1
    if not t.blocks and not t.plates:      # a bare matrix of numbers, no header
        rows = [(k, r) for k, r in enumerate(grid) if sum(_num(c) is not None for c in r) >= 2]
        if len(rows) >= 3:
            width = max(len(r) for _, r in rows)
            b = Block(name, -1, [f"column {j + 1}" for j in range(width)])
            b.rows = rows
            t.blocks.append(b)
    for b in t.blocks:
        width = max(len(b.headers), max((len(r) for _, r in b.rows), default=0))
        for j in range(width):
            h = b.headers[j] if j < len(b.headers) and b.headers[j] else f"column {j + 1}"
            col = Column(name, h, j, getattr(b, "section", None))
            for k, r in b.rows:
                text = r[j].strip() if j < len(r) else ""
                col.rows.append(k)
                col.texts.append(text)
                col.vals.append(_num(text))
            b.__dict__.setdefault("cols", []).append(col)
            t.columns.append(col)
    return t


def _measured(col):
    """A column of measured values: mostly numbers, not an identifier/design/annotation column, mostly distinct."""
    nums = col.numeric()
    if len(nums) < 3 or len(nums) < 0.6 * sum(1 for x in col.texts if x):
        return False
    if SKIP_HEADER.search(col.header) or WELL_RE.match(col.header):
        return False
    vals = [v for _, _, v in nums]
    distinct = len(set(vals))
    if distinct < 3 or (len(vals) >= 20 and distinct < 0.3 * len(vals)):
        return False
    if len(vals) >= 5 and _progression(vals) and distinct == len(vals):
        return False
    return True


def _info(texts, vals):
    """Information per cell, in significant digits, discounted for values common in their column."""
    cnt = Counter(vals)
    n = len(vals)
    out = []
    for t, v in zip(texts, vals):
        if v is None:
            out.append(0.0)
            continue
        c = cnt[v]
        if c <= 2 or c <= 0.05 * n:
            out.append(float(sig_digits(t)))
        else:
            out.append(max(0.0, math.log10(n / c)))
    return out


def _integer_small(vals_texts):
    """All whole numbers with a median under 100 (peptide counts, small integer annotations)."""
    if not all(_is_integer_text(t) for t, _ in vals_texts):
        return False
    vals = [abs(v) for _, v in vals_texts]
    return bool(vals) and float(np.median(vals)) < 100


# ------------------------------------------------------------------ table checks
def _cell_runs(seqs, min_info, min_len=MIN_RUN):
    """Runs of identical values shared by two sequences at a fixed offset (or by one sequence at two places).
    seqs: list of (key, texts, vals, info). Returns [(ka, start_a, kb, start_b, length, info)]."""
    index = defaultdict(list)
    for si, (_, texts, vals, info) in enumerate(seqs):
        for i, v in enumerate(vals):
            if v is not None and info[i] >= 1.0:
                index[v].append((si, i))
    pairs = defaultdict(set)      # (sa, sb, offset) -> positions i in a
    for v, pos in index.items():
        if len(pos) < 2 or len(pos) > 40:
            continue
        for x in range(len(pos)):
            for y in range(x + 1, len(pos)):
                (sa, ia), (sb, ib) = pos[x], pos[y]
                if (sa, ia) > (sb, ib):
                    (sa, ia), (sb, ib) = (sb, ib), (sa, ia)
                if sa == sb and ia == ib:
                    continue
                pairs[(sa, sb, ib - ia)].add(ia)
    out = []
    for (sa, sb, off), starts in pairs.items():
        if len(starts) < 2:
            continue
        va, vb = seqs[sa][2], seqs[sb][2]

        def same(k):
            j = k + off
            return 0 <= j < len(vb) and va[k] == vb[j]

        s = sorted(starts)
        a0 = end = s[0]
        for i in s[1:] + [None]:
            # a run continues across cells that are equal on both sides but carry little information (zeros, blanks)
            if i is not None and i - end <= 50 and all(same(k) for k in range(end + 1, i)):
                end = i
                continue
            n = end - a0 + 1
            if sa == sb and off < n:      # overlapping with itself: a repeated pattern, not a copy
                n = off
            if n >= min_len:
                inf = sum(seqs[sa][3][a0:a0 + n])
                vals = [v for v in va[a0:a0 + n] if v is not None]
                if inf >= min_info and len(set(vals)) >= 3 and not _progression(vals):
                    out.append((sa, a0, sb, a0 + off, n, inf))
            if i is not None:
                a0 = end = i
    return out


def _column_checks(tables):
    seqs, meta = [], []
    for t in tables:
        for b in t.blocks:
            cols = b.__dict__.get("cols", [])
            for col in cols:
                if not _measured(col) or _id_determined(col, cols):
                    continue
                nums = col.numeric()
                if _integer_small([(x, v) for _, x, v in nums]):
                    continue
                info = _info(col.texts, col.vals)
                seqs.append((col.file, col.texts, col.vals, info))
                meta.append(col)
    found = []
    for sa, a0, sb, b0, n, inf in _cell_runs(seqs, MIN_INFO_RUN):
        ca, cb = meta[sa], meta[sb]
        # the sections of one instrument export report several statistics of the same measurement (Peak and Trimmed
        # Peak, the bead counts in every section): repeats between them are the format, not a copy
        if ca.file == cb.file and ca.section and cb.section and ca.section != cb.section:
            continue
        whole = n >= 0.9 * len(ca.numeric()) and n >= 0.9 * len(cb.numeric())
        where_a = f"{ca.file} column '{ca.header}' rows {ca.rows[a0] + 1}-{ca.rows[a0 + n - 1] + 1}"
        where_b = f"{cb.file} column '{cb.header}' rows {cb.rows[b0] + 1}-{cb.rows[b0 + n - 1] + 1}"
        found.append({"kind": "columns" if whole else "block", "files": sorted({ca.file, cb.file}),
                      "a": where_a, "b": where_b, "col_a": ca.header, "col_b": cb.header, "cells": n, "digits": round(inf, 1),
                      "values": ca.texts[a0:a0 + min(n, 6)]})
    return found


def _row_checks(tables):
    """Records (rows of a header table) with different labels that share most of their measured values: at least 3
    identical uncommon values in the same columns, half or more of the row's measured cells."""
    found = []
    for t in tables:
        for b in t.blocks:
            cols = b.__dict__.get("cols", [])
            measured = [c for c in cols if _measured(c)]
            if len(measured) < 3:
                continue
            labels_cols = [c for c in cols if c not in measured and not c.numeric() and any(c.texts)]
            per_row_unique = {c.col for c in labels_cols if len(set(c.texts)) >= 0.9 * len(c.texts)}
            infos = {c.col: _info(c.texts, c.vals) for c in measured}
            n_meas = [sum(c.vals[k] is not None for c in measured) for k in range(len(b.rows))]
            shared = defaultdict(lambda: [0, 0.0])
            for c in measured:
                index = defaultdict(list)
                for k, v in enumerate(c.vals):
                    if v is not None and infos[c.col][k] >= 1.0:
                        index[v].append(k)
                for ks in index.values():
                    if 2 <= len(ks) <= 20:
                        for x in range(len(ks)):
                            for y in range(x + 1, len(ks)):
                                e = shared[(ks[x], ks[y])]
                                e[0] += 1
                                e[1] += infos[c.col][ks[x]]
            items = []
            for (ka, kb), (n, inf) in shared.items():
                if n < 3 or inf < MIN_INFO_ROW or n < 0.5 * max(n_meas[ka], n_meas[kb]):
                    continue
                la = tuple(c.texts[ka] for c in labels_cols if c.col not in per_row_unique)
                lb = tuple(c.texts[kb] for c in labels_cols if c.col not in per_row_unique)
                if la == lb and la:
                    continue        # replicate rows of one sample: the replicate check
                shown = [" / ".join(x for x in (c.texts[k] for c in labels_cols) if x)[:60] for k in (ka, kb)]
                items.append({"files": [t.name], "records": [f"{t.name} row {b.rows[k][0] + 1}" + (f" ({lab})" if lab
                                                                                                   else "")
                                                             for k, lab in zip((ka, kb), shown)],
                              "n_values": n, "digits": round(inf, 1)})
            found += items
    return found


def _plate_checks(tables):
    plates = [(t, p) for t in tables for p in t.plates if p.numeric]
    found = []
    if not plates:
        return found
    index = defaultdict(list)
    grids = []
    for pi, (t, p) in enumerate(plates):
        flat = [(r, c, x) for r, row in enumerate(p.cells) for c, x in enumerate(row) if _num(x) is not None]
        vals = [_num(x) for _, _, x in flat]
        if len(flat) < 6 or len(set(vals)) < 0.5 * len(vals):
            grids.append(None)       # a layout of design values (doses), not measurements
            continue
        if all(_is_integer_text(x) for _, _, x in flat) and float(np.median(np.abs(vals))) < 100:
            grids.append(None)
            continue
        info = dict(zip([(r, c) for r, c, _ in flat], _info([x for _, _, x in flat], vals)))
        grids.append(info)
        for (r, c, x), v in zip(flat, vals):
            if info[(r, c)] >= 2.0:
                index[v].append((pi, r, c))
    offsets = defaultdict(set)
    for v, pos in index.items():
        if len(pos) < 2 or len(pos) > 30:
            continue
        for x in range(len(pos)):
            for y in range(x + 1, len(pos)):
                (pa, ra, ca), (pb, rb, cb) = pos[x], pos[y]
                if (pa, ra, ca) > (pb, rb, cb):
                    (pa, ra, ca), (pb, rb, cb) = (pb, rb, cb), (pa, ra, ca)
                offsets[(pa, pb, rb - ra, cb - ca)].add((ra, ca))
    n_in_file = Counter(t.name for t, _ in plates)
    for (pa, pb, dr, dc), cells in offsets.items():
        if len(cells) < 4 or (pa == pb and dr == 0 and dc == 0):
            continue
        for comp in _components(cells):
            if len(comp) < 4:
                continue
            if pa == pb and any((r + dr, c + dc) in comp for r, c in comp):
                comp = {rc for rc in comp if (rc[0] + dr, rc[1] + dc) not in comp}   # overlapping self-shift
                if len(comp) < 4:
                    continue
            inf = sum(grids[pa][rc] for rc in comp)
            vals = [_num(plates[pa][1].cells[r][c]) for r, c in comp]
            if inf < MIN_INFO_PLATE or len(set(vals)) < 3:
                continue
            ta, a = plates[pa]
            tb, b = plates[pb]
            rs = [r for r, _ in comp]
            cs = [c for _, c in comp]
            box_a = f"{_well(min(rs), min(cs))}:{_well(max(rs), max(cs))}"
            box_b = f"{_well(min(rs) + dr, min(cs) + dc)}:{_well(max(rs) + dr, max(cs) + dc)}"
            found.append({"files": sorted({ta.name, tb.name}), "a": f"{a.name(n_in_file[ta.name])} wells {box_a}",
                          "b": f"{b.name(n_in_file[tb.name])} wells {box_b}", "cells": len(comp),
                          "digits": round(inf, 1)})
    return found


def _components(cells):
    cells = set(cells)
    out = []
    while cells:
        stack = [cells.pop()]
        comp = set(stack)
        while stack:
            r, c = stack.pop()
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    nb = (r + dr, c + dc)
                    if nb in cells:
                        cells.remove(nb)
                        comp.add(nb)
                        stack.append(nb)
        out.append(comp)
    return out


def _terminal_digits(tables):
    from scipy.stats import chisquare
    found = []
    for t in tables:
        cols = [c for c in t.columns if _measured(c)]
        cols += [_plate_column(t, p) for p in t.plates if p.numeric]
        for col in cols:
            nums = [(x, v) for _, x, v in col.numeric()]
            if not nums or all(_is_integer_text(x) for x, _ in nums):
                continue
            nums = [(x, v) for x, v in nums if 3 <= sig_digits(x) <= 7 and "e" not in x.lower()]
            if len(nums) < TERMINAL_MIN_N:
                continue
            dec = Counter(decimals(x) for x, _ in nums)
            top = max(dec)
            use = [x for x, _ in nums if decimals(x) == top]
            # values printed to a fixed number of significant digits, then to fixed decimals: the larger values end in
            # a padding zero (1001.0 next to 386.1); a magnitude class almost all ending in 0 is left out
            mag = defaultdict(list)
            for x in use:
                mag[len(x.strip().lstrip("+-").split(".")[0].lstrip("0"))].append(x)
            use = [x for xs in mag.values() if not (len(xs) >= 10 and len(mag) > 1 and
                                                    sum(x.strip()[-1] == "0" for x in xs) >= 0.9 * len(xs))
                   for x in xs]
            stripped = len(dec) > 1          # trailing zeros dropped (10.4 for 10.40): 0 can never be the last digit
            last = Counter(int(x.strip()[-1]) for x in use)
            digits = list(range(1, 10)) if stripped else list(range(10))
            obs = np.array([last.get(d, 0) for d in digits], dtype=float)
            n = obs.sum()
            if n < TERMINAL_MIN_N or sum(o > 0 for o in obs) <= 5:      # an instrument that rounds to a step
                continue
            p = float(chisquare(obs).pvalue)
            w = float(math.sqrt(((obs - n / len(digits)) ** 2 / (n / len(digits))).sum() / n))
            if p >= TERMINAL_P_INFO:
                continue
            sev = "warn" if p < TERMINAL_P_WARN and w >= TERMINAL_W_WARN else "info"
            found.append({"files": [t.name], "column": col.header, "n": int(n), "p": p, "w": round(w, 3),
                          "counts": {str(d): int(c) for d, c in zip(digits, obs)}, "severity": sev})
    return found


def _plate_column(t, p):
    col = Column(t.name, f"plate {p.idx + 1}", -1)
    for r, row in enumerate(p.cells):
        for c, x in enumerate(row):
            col.rows.append(p.top + r)
            col.texts.append(x)
            col.vals.append(_num(x))
    return col


def _computed(col):
    """Values printed at full floating-point precision (more than 8 significant digits): computed, not read off an
    instrument, so identical values can come from identical computations."""
    nums = col.numeric()
    return bool(nums) and float(np.median([sig_digits(x) for _, x, _ in nums])) > 8


def _id_determined(col, cols):
    """A per-sample covariate: the column's value is fixed by one or two label columns that repeat (a sample's
    dilution or total protein written on each of its rows; one lane's value repeated for every analysis method), so
    its values repeat by design. Labels are text columns and whole-number identifier columns."""
    n = len(col.vals)
    labels = [c for c in cols if c is not col and any(c.texts) and
              (not c.numeric() or (SKIP_HEADER.search(c.header) and all(_is_integer_text(x) for _, x, _ in
                                                                         c.numeric())))]
    keys = [(c,) for c in labels] + [(a, b) for i, a in enumerate(labels) for b in labels[i + 1:]]
    for key in keys[:60]:
        tags = list(zip(*(c.texts for c in key)))
        if len(set(tags)) >= n or len(set(tags)) < 2:
            continue
        seen = {}
        ok = True
        for t, v in zip(tags, col.vals):
            if v is None:
                continue
            if seen.setdefault(t, v) != v:
                ok = False
                break
        if ok and len(set(seen.values())) >= 2 and len(seen) < sum(v is not None for v in col.vals):
            return True
    return False


def _replicate_sets(tables):
    """Replicate sets: rows of a header table with the same labels (wells and other per-row identifiers left out),
    and wells of a plate grid that a layout (grid or well list) gives the same label."""
    sets = []      # (file, column, [(text, value, where)])
    for t in tables:
        for b in t.blocks:
            cols = b.__dict__.get("cols", [])
            n = len(b.rows)
            label_cols = [c for c in cols if not c.numeric() and any(c.texts) and len(set(c.texts)) < 0.9 * n]
            if not any(REPLICATE_KEY.search(c.header) for c in label_cols):
                continue
            groups = defaultdict(list)
            for k in range(n):
                key = tuple(c.texts[k] for c in label_cols)
                if any(key):
                    groups[key].append(k)
            groups = {k: v for k, v in groups.items() if 2 <= len(v) <= 6}
            if len(groups) < 6:
                continue
            for c in cols:
                if not _measured(c) or _computed(c):
                    continue
                sets.append((t.name, c.header, [[(c.texts[k], c.vals[k], f"row {b.rows[k][0] + 1}")
                                                 for k in ks if c.vals[k] is not None] for ks in groups.values()]))
    layouts = _layouts(tables)
    for t in tables:
        for p in t.plates:
            if not p.numeric:
                continue
            lay = _layout_for(t.name, p, layouts)
            if not lay:
                continue
            groups = defaultdict(list)
            for r, row in enumerate(p.cells):
                for c, x in enumerate(row):
                    lab = lay.get((r, c))
                    if lab and _num(x) is not None:
                        groups[lab].append((x, _num(x), _well(r, c)))
            groups = [g for g in groups.values() if 2 <= len(g) <= 6]
            if len(groups) >= 6:
                sets.append((t.name, f"plate {p.idx + 1}", groups))
    return sets


def _layouts(tables):
    """{file: [ {(row, col): label} ]} from label grids and from well lists (a column of A1/A01 ... and labels)."""
    out = defaultdict(list)
    for t in tables:
        for p in t.plates:
            if not p.numeric:
                out[t.name].append({(r, c): x for r, row in enumerate(p.cells) for c, x in enumerate(row) if x})
        for b in t.blocks:
            cols = b.__dict__.get("cols", [])
            wc = next((c for c in cols if sum(bool(WELL_RE.match(x)) for x in c.texts) >= 0.8 * len(c.texts)), None)
            if wc is None:
                continue
            labs = [c for c in cols if c is not wc and not c.numeric() and any(c.texts)]
            if not labs:
                continue
            lay = {}
            for k, x in enumerate(wc.texts):
                m = WELL_RE.match(x)
                if m:
                    lay[(ord(m.group(1).upper()) - 65, int(m.group(2)) - 1)] = " / ".join(c.texts[k] for c in labs)
            if lay:
                out[t.name].append(lay)
    return out


def _layout_for(name, plate, layouts):
    stem = Path(name).stem.lower()
    own = [lay for lay in layouts.get(name, [])]
    if own:
        return own[0]
    best, score = None, 0
    for other, lays in layouts.items():
        o = Path(other).stem.lower()
        common = len(next((stem[:i] for i in range(min(len(stem), len(o)), 0, -1) if stem[:i] == o[:i]), ""))
        if common > score and lays:
            best, score = lays[0], common
    if best is None and len([1 for lays in layouts.values() for _ in lays]) == 1:
        best = next(lay for lays in layouts.values() for lay in lays)
    return best


def _replicate_checks(tables):
    from scipy.stats import chi2
    found = []
    for name, column, groups in _replicate_sets(tables):
        cvs = []         # (log10 |mean|, CV) of the sets with a spread
        groups = [g for g in groups if all(abs(v) < 1e100 for _, v, _ in g)]
        for g in groups:
            vals = np.array([v for _, v, _ in g], dtype=float)
            if len(vals) >= 2 and np.mean(vals) != 0 and np.std(vals) > 0:
                cvs.append((math.log10(abs(float(np.mean(vals)))), float(np.std(vals, ddof=1) / abs(np.mean(vals)))))
        if len(cvs) < 5:
            continue
        cv_all = float(np.median([c for _, c in cvs]))

        def local_cv(mean):
            """The CV of the sets nearest in magnitude (CVs grow towards the background)."""
            lm = math.log10(abs(mean)) if mean else 0.0
            near = sorted(cvs, key=lambda x: abs(x[0] - lm))[:REPLICATE_NEIGHBOURS]
            return float(np.median([c for _, c in near]))
        allv = [v for g in groups for _, v, _ in g]
        lo, hi = min(allv), max(allv)
        hits = []
        for g in groups:
            if len(g) < 2:
                continue
            texts = [x for x, _, _ in g]
            if min(sig_digits(x) for x in texts) < 3:
                continue
            vals = np.array([v for _, v, _ in g], dtype=float)
            if hi > lo and (np.all(vals >= hi - 0.01 * (hi - lo)) or np.all(vals <= lo + 0.01 * (hi - lo))):
                continue      # at a bound of the scale (a fit limit, r2 near 1): spread is squeezed
            unit = 10.0 ** -max(decimals(x) for x in texts)
            cv = local_cv(float(np.mean(vals)))
            sd_pred = cv * abs(float(np.mean(vals)))
            if sd_pred <= 0:
                continue
            s = float(np.std(vals, ddof=1))
            s_eff2 = s * s + unit * unit / 12.0
            k = len(vals)
            if not (math.isfinite(s_eff2) and math.isfinite(sd_pred)) or max(abs(vals)) > 1e100:
                continue
            p = float(chi2.cdf((k - 1) * (s_eff2 / sd_pred) / sd_pred, k - 1))
            p_same = float(chi2.cdf((k - 1) * (unit * unit / 12.0 / sd_pred) / sd_pred, k - 1))
            hits.append((p, g, s, p_same, cv))
        if not hits:
            continue
        m = len(hits)
        # several sets identical to all printed digits, each one plausible alone: more than chance allows?
        same = [h for h in hits if h[2] == 0]
        expected = sum(h[3] for h in hits)
        if len(same) >= 2:
            from scipy.stats import poisson
            p_many = float(poisson.sf(len(same) - 1, expected))
            if p_many < REPLICATE_P_INFO and all(min(1.0, h[0] * m) >= REPLICATE_P_INFO for h in same):
                found.append({"files": [name], "column": column,
                              "where": ["+".join(w for _, _, w in h[1]) for h in same[:6]],
                              "values": [h[1][0][0] for h in same[:6]], "p": p_many, "typical_cv": round(cv_all, 4),
                              "identical": True, "n_identical": len(same), "expected": round(expected, 2),
                              "severity": "warn" if p_many < REPLICATE_P_WARN else "info",
                              "sets": [[w for _, _, w in h[1]] for h in same[:20]]})
        for p, g, s, _, cv in hits:
            padj = min(1.0, p * m)
            # identical to all printed digits: REPLICATE_P_INFO; merely tight sets need much stronger evidence
            if padj < (REPLICATE_P_INFO if s == 0 else REPLICATE_P_TIGHT):
                found.append({"files": [name], "column": column, "where": [w for _, _, w in g],
                              "values": [x for x, _, _ in g], "p": padj, "typical_cv": round(cv, 4),
                              "identical": s == 0, "severity": "warn" if padj < REPLICATE_P_WARN else "info"})
    return found


def _constant_checks(tables, sheet_text):
    found = []
    sheet_nums = _sheet_numbers(sheet_text)
    for t in tables:
        cols = [c for c in t.columns if not SKIP_HEADER.search(c.header)]
        cols += [_plate_column(t, p) for p in t.plates if p.numeric]
        for col in cols:
            nums = [(x, v) for _, x, v in col.numeric()]
            if len(nums) < 20 or all(_is_integer_text(x) for x, _ in nums):
                continue
            vals = [v for _, v in nums]
            cnt = Counter(v for v in vals if v > 0)
            if not cnt:
                continue
            v, c = cnt.most_common(1)[0]
            if c < max(CONSTANT_MIN, CONSTANT_FRAC * len(vals)) or v != min(x for x in vals if x > 0):
                continue
            rest = [x for x in vals if x != v]
            if len(rest) < 10 or len(set(rest)) < 0.5 * len(rest):
                continue
            if min(rest) < CONSTANT_GAP * v and c < max(2 * CONSTANT_MIN, CONSTANT_BIG * len(vals)):
                continue
            text = next(x for x, y in nums if y == v)
            named = any(abs(v - s) <= 1e-9 * max(1, abs(s)) or abs(2 * v - s) <= 1e-9 * max(1, abs(s))
                        for s in sheet_nums)
            found.append({"files": [t.name], "column": col.header, "value": text, "count": c, "n": len(vals),
                          "named_in_sheet": named, "severity": "info" if named else "warn"})
    return found


def _sheet_numbers(text):
    from .colkinds import sheet_numbers
    return {v for v in sheet_numbers(text or "") if v > 0}


def _grim_checks(tables):
    found = []
    for t in tables:
        for b in t.blocks:
            cols = b.__dict__.get("cols", [])
            means = [c for c in cols if re.search(r"(?:^|[_\W])(mean|average|avg)(?:$|[_\W])", c.header, re.I)]
            ns = [c for c in cols if re.fullmatch(r"\s*(n|N|n[_ ]\w+|count|n of \w+)\s*", c.header)]
            if not means or not ns:
                continue
            ncol = ns[0]
            for mc in means:
                context = mc.header + " " + " ".join(c.header for c in cols)
                for k in range(len(b.rows)):
                    row_text = " ".join(x for x in (c.texts[k] for c in cols) if _num(x) is None)
                    if not COUNT_WORDS.search(context + " " + row_text):
                        continue
                    mt, nt = mc.texts[k], ncol.texts[k]
                    m, n = _num(mt), _num(nt)
                    if m is None or n is None or not _is_integer_text(nt) or n < 1:
                        continue
                    d = decimals(mt)
                    n = int(n)
                    if d == 0 or n >= 10 ** d:
                        continue
                    if not _grim_ok(m, n, d):
                        found.append({"files": [t.name], "where": f"{t.name} row {b.rows[k][0] + 1}",
                                      "mean": mt, "n": n, "column": mc.header})
    return found


def _grim_ok(mean, n, d):
    half = 0.5 * 10 ** -d + 1e-9
    lo, hi = math.floor((abs(mean) - half) * n), math.ceil((abs(mean) + half) * n)
    return any(abs(total / n - abs(mean)) <= half for total in range(lo, hi + 1))


# ------------------------------------------------------------------ images
def _gray(path):
    """The image as a 2-D float array: channels averaged after scaling each to its own range, stacks and movies as
    the mean of up to 64 planes."""
    p = Path(path)
    if p.suffix.lower() in (".tif", ".tiff"):
        import tifffile
        try:
            arr = tifffile.imread(p)
        except Exception:  # noqa: BLE001 - compressed TIFFs without imagecodecs: the assay reader's fallback
            from .assays.ihc import read_image
            arr = read_image(p)[0]
    else:
        from PIL import Image
        with Image.open(p) as im:
            arr = np.asarray(im)
    arr = np.asarray(arr)
    arr = np.squeeze(arr)
    if arr.ndim == 2:
        return arr.astype(np.float32)
    if arr.ndim == 3 and arr.shape[-1] in (3, 4) and arr.shape[0] > 8:
        return arr[..., :3].astype(np.float32).mean(axis=-1)
    while arr.ndim > 2:
        ax = arr.ndim - 1 if arr.shape[-1] <= 4 and arr.shape[-1] < arr.shape[0] else 0
        n = arr.shape[ax]
        idx = np.linspace(0, n - 1, min(n, 64)).round().astype(int)
        sub = np.take(arr, idx, axis=ax).astype(np.float32)
        if n <= 8:      # channels: each scaled to its range
            mn = sub.min(axis=tuple(i for i in range(sub.ndim) if i != ax), keepdims=True)
            mx = sub.max(axis=tuple(i for i in range(sub.ndim) if i != ax), keepdims=True)
            sub = (sub - mn) / np.maximum(mx - mn, 1e-9)
        arr = sub.mean(axis=ax)
    return arr.astype(np.float32)


def _reduce(g, side):
    """Block-mean downsampling by an integer factor so the longer side is at most `side`; returns (image, factor)."""
    f = max(1, int(math.ceil(max(g.shape) / side)))
    if f == 1:
        return g, 1
    h, w = (g.shape[0] // f) * f, (g.shape[1] // f) * f
    return g[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3)), f


def _thumb(g, n):
    from skimage.transform import resize
    small, _ = _reduce(g, 2 * n)          # block means first: a Gaussian on the full image is slow
    return resize(small, (n, n), anti_aliasing=True, preserve_range=True).astype(np.float32)


def _phash_bits(t32):
    from scipy.fft import dctn
    d = dctn(t32, norm="ortho")[:8, :8].flatten()[1:]
    return d > np.median(d)


DIHEDRAL = [("as is", lambda a: a), ("rotated 90", lambda a: np.rot90(a, 1)), ("rotated 180", lambda a: np.rot90(a, 2)),
            ("rotated 270", lambda a: np.rot90(a, 3)), ("flipped left-right", np.fliplr),
            ("flipped up-down", np.flipud), ("transposed", lambda a: a.T),
            ("flipped and rotated", lambda a: np.rot90(np.fliplr(a), 1))]


def _resid(a):
    from scipy.ndimage import gaussian_filter
    return a - gaussian_filter(a, 1.5)


def _corr(a, b):
    a = a.ravel() - a.mean()
    b = b.ravel() - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den > 0 else 0.0


def _affine_resid(a, b):
    """SD of b - (alpha * a + beta), least squares: what is left after a brightness/contrast change."""
    a = a.ravel().astype(np.float64)
    b = b.ravel().astype(np.float64)
    A = np.stack([a, np.ones_like(a)], axis=1)
    coef, *_ = np.linalg.lstsq(A, b, rcond=None)
    return float(np.std(b - A @ coef))


def _noise_sigma(g):
    d = np.diff(g, axis=1).ravel()
    return float(np.median(np.abs(d - np.median(d))) * 1.4826 / math.sqrt(2)) if d.size else 0.0


class _Full:
    """Full-resolution images, loaded again only to confirm a candidate (a few kept)."""

    def __init__(self, paths):
        self.paths, self.cache = paths, {}

    def __call__(self, name):
        if name not in self.cache:
            if len(self.cache) >= 4:
                self.cache.pop(next(iter(self.cache)))
            self.cache[name] = _gray(self.paths[name])
        return self.cache[name]


# channel and plane tokens in file names: images whose names are equal once these are masked show one field
# Yokogawa ..T0001F001L01A02Z01C02: time point, field, action, plane, channel
_YOKOGAWA = re.compile(r"(T\d{4})(F\d{3}L\d\d)(A\d\d)(Z\d\d)(C\d\d)")
_CHANNEL_RES = [
    re.compile(r"(?<![a-z])ch(?:annel)?[ _-]?\d{1,2}(?!\d)", re.I),            # ch1, channel_2, -ch1sk1fk1fl1
    re.compile(r"(?<![A-Za-z0-9])[cCwW]\d{1,2}(?!\d)"),                       # _c0, _w1 (MetaXpress), -C1
    re.compile(r"(?<![a-z])c=\d{1,2}(?!\d)", re.I),                           # C=0 (Fiji)
    re.compile(r"(?<![a-z])(?:orig)?(?:dapi|hoechst|e?gfp|yfp|cfp|rfp|mcherry|tdtomato|fitc|tritc|txred|texasred|"
               r"cy[357]|af\d{3}|alexa[ _-]?\d{3}|brightfield)(?![a-z])", re.I),  # dye names
    re.compile(r"(?<![A-Za-z])(?:Orig)?(?:DNA|RNA|ER|AGP|Mito|MITO|BF|DIC)(?![a-z])"),  # Cell Painting channel names
]
_PLANE_RES = [
    re.compile(r"(?<=f\d\d)p\d\d(?=-ch)"),                                     # Opera/Phenix r01c01f01p02-ch1
    re.compile(r"(?<![A-Za-z0-9])(?:z|plane|slice|frame|time|tp)[ _-]?\d{1,4}(?!\d)", re.I),   # _z03, frame_12
    re.compile(r"(?<![A-Za-z0-9])t\d{3,}(?!\d)", re.I),                         # _t001 (frames; _t1 is a tile)
]
MAX_CHANNELS = 10                 # more distinct channel tokens than this under one name: a series, not channels


def _channel_key(name):
    """(the name with channel and plane tokens masked, the channel tokens, the plane tokens), or None when the name
    has neither."""
    ch, pl = [], []

    def mask(store):
        def sub(m):
            store.append(m.group(0).lower())
            return "\0"
        return sub

    def yoko(m):
        pl.extend([m.group(1).lower(), m.group(4).lower()])
        ch.extend([m.group(3).lower(), m.group(5).lower()])
        return "\0" + m.group(2) + "\0\0\0"
    key = _YOKOGAWA.sub(yoko, name)
    for rx in _PLANE_RES:
        key = rx.sub(mask(pl), key)
    for rx in _CHANNEL_RES:
        key = rx.sub(mask(ch), key)
    return (key, tuple(ch), tuple(pl)) if ch or pl else None


def _channel_pairs(names):
    """Pairs (name a, name b), sorted, of images of one field: names equal but for differing channel tokens (the
    channels of a field, at most MAX_CHANNELS) or plane/frame tokens (the planes of a stack, the frames of a series,
    saved as separate files). Their cells are the same, so their fine grain correlates like a re-saved copy's."""
    groups = defaultdict(list)
    for n in names:
        k = _channel_key(n)
        if k:
            groups[k[0]].append(((k[1], k[2]), k[1], n))
    out = set()
    for members in groups.values():
        if len({c for _, c, _ in members}) > MAX_CHANNELS:
            continue
        out |= {tuple(sorted((a, b))) for i, (ta, _, a) in enumerate(members) for tb, _, b in members[i + 1:]
                if ta != tb}
    return out


def _rank_image(g):
    """Each pixel's rank in its image, scaled to 0-1 (ties share their mean rank): the same for any monotone change of
    intensities, clipping to a range included."""
    from scipy.stats import rankdata
    return (rankdata(g, method="average").reshape(g.shape) / g.size).astype(np.float32)


def _match_distribution(src, ref):
    """src's pixels given ref's intensity distribution, in src's order (histogram matching): a copy saved at a lower
    bit depth, clipped or gamma-changed is turned back into what it was made from, quantisation included."""
    s = src.ravel()
    q = np.sort(ref.ravel()).astype(np.float32)
    if q.size != s.size:
        q = np.interp(np.linspace(0, q.size - 1, s.size), np.arange(q.size), q).astype(np.float32)
    out = np.empty(s.size, dtype=np.float32)
    out[np.argsort(s, kind="stable")] = q
    return out.reshape(src.shape)


def _levels(g):
    return int(np.unique(g[::2, ::2]).size)


def _matched_fine_grain_r(fa, fb, levels=None):
    """Fine-grain r after giving the image with more intensity levels the other's distribution. An 8-bit or JPEG copy
    of a dim 16-bit image, or one clipped at a percentile, loses or flattens the fine grain the plain comparison
    relies on (r 0.26-0.6 on Cell Painting fields); matched, such copies give r >= 0.97, while neighbouring planes and
    channels of one field keep their plain r (eval/forensics_bench)."""
    la, lb = levels or (_levels(fa), _levels(fb))
    if la >= lb:
        fa = _match_distribution(fa, fb)
    else:
        fb = _match_distribution(fb, fa)
    return _corr(_resid(_thumb(fa, 256)), _resid(_thumb(fb, 256)))


def _near_duplicates(imgs, full, channels=frozenset()):
    """Pairs of images that are the same picture: pixel-identical, or the same after flips/rotation, intensity
    rescaling or re-saving (low-resolution hash close, and the fine-grain noise matches).
    imgs: [(name, sha256, reduced image, reduction factor)]. channels: pairs of names that are images of one field
    (channels, planes, frames), checked for identical pixels only (their cells, and so their fine grain, are the
    same). The hash is taken of the image and of its pixel ranks (a copy clipped or saved at another bit depth keeps
    its ranks), and the fine grain is compared as it is and after matching the intensity distributions."""
    found = []
    items = []
    for name, sha, g, f in imgs:
        t32 = _thumb(g, 32)
        r32 = _thumb(_rank_image(_reduce(g, 256)[0]), 32)
        items.append((name, sha, g, t32, (_phash_bits(t32), r32, _phash_bits(r32))))
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            na, sha_a, ga, ta, (ha, ra, hra) = items[i]
            nb, sha_b, gb, tb, (_, rb, _) = items[j]
            if sha_a == sha_b:
                continue      # byte copies: intake.duplicate_file
            if tuple(sorted((na, nb))) in channels:
                if ga.shape == gb.shape and np.array_equal(ga, gb) and np.array_equal(full(na), full(nb)):
                    found.append({"kind": "identical", "files": [na, nb], "how": "as is", "hash_bits": 0,
                                  "channels": True})
                continue
            best = None
            for how, fn in DIHEDRAL:
                hb = _phash_bits(np.ascontiguousarray(fn(tb)))
                hrb = _phash_bits(np.ascontiguousarray(fn(rb)))
                dist = min(int((ha != hb).sum()), int((hra != hrb).sum()))
                if dist <= PHASH_MAX_BITS and (best is None or dist < best[1]):
                    best = (how, dist, fn)
            if best is None:
                continue
            how, dist, fn = best
            fa, fb = full(na), np.ascontiguousarray(fn(full(nb)))
            if fa.shape == fb.shape and np.array_equal(fa, fb):
                found.append({"kind": "identical", "files": [na, nb], "how": how, "hash_bits": dist})
                continue
            n = 256
            r = _corr(_resid(_thumb(fa, n)), _resid(_thumb(fb, n)))
            matched = False
            la, lb = _levels(fa), _levels(fb)
            if r < NEAR_DUP_RESID_R and (min(la, lb) <= 256 or max(la, lb) >= 4 * min(la, lb)):
                # one of them has far fewer intensity levels: possibly a copy saved at a lower bit depth
                rm = _matched_fine_grain_r(fa, fb, (la, lb))
                if rm >= NEAR_DUP_RESID_R:
                    r, matched = rm, True
            if r >= NEAR_DUP_RESID_R:
                found.append({"kind": "near", "files": [na, nb], "how": how, "hash_bits": dist,
                              "fine_grain_r": round(r, 3), **({"intensities_matched": True} if matched else {})})
    return found


def _window_keys(g):
    """Robust keys of every 16x16 window (stride 1), indexed by the window's top-left corner: the 8 lowest-frequency
    DCT coefficients of the window scaled to unit contrast, quantised; windows without texture (flat or saturated
    background) get key 0."""
    from scipy.ndimage import correlate1d, uniform_filter
    B = BLOCK
    h, w = g.shape
    if h < 2 * B or w < 2 * B:
        return None
    x = np.arange(B)
    basis = [np.cos(np.pi * (2 * x + 1) * u / (2 * B)).astype(np.float32) for u in range(3)]
    off, hh, ww = B // 2, h - B + 1, w - B + 1      # an even-length filter at i covers [i - B/2, i + B/2)
    valid = (slice(off, off + hh), slice(off, off + ww))
    mean = uniform_filter(g, B, mode="nearest")
    sq = uniform_filter(g * g, B, mode="nearest")
    std = np.sqrt(np.maximum(sq - mean * mean, 0))[valid]
    rows = [correlate1d(g, b, axis=1, mode="nearest") for b in basis]
    feats = [correlate1d(rows[u], basis[v], axis=0, mode="nearest")[valid]
             for u in range(3) for v in range(3) if (u, v) != (0, 0)]
    F = np.stack(feats, axis=-1)
    sigma = _noise_sigma(g)
    rng = float(np.percentile(g, 99.5) - np.percentile(g, 0.5)) or 1.0
    flat = std < max(2.0 * sigma, 0.01 * rng)
    q = np.round(F / (std[..., None] * B + 1e-9) / 0.12).astype(np.int64)
    weights = np.random.default_rng(7).integers(1, 2 ** 61, size=q.shape[-1], dtype=np.int64)
    keys = (q * weights).sum(axis=-1)
    keys[flat] = 0
    return keys


def _reduce_by(g, f):
    if f == 1:
        return g
    h, w = (g.shape[0] // f) * f, (g.shape[1] // f) * f
    return g[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3))


def _keysets(ii, g, side, phases=True, max_f=2):
    """Window keys of image ii reduced by an integer factor F to at most `side` pixels a side. With phases (F up to
    max_f), keys at every phase of the reduction grid as well, so a copy that is not aligned to the grid still matches
    exactly in some pair of phases. Returns [(image index, keys, F, (phase y, phase x))]."""
    F = max(1, int(math.ceil(max(g.shape) / side)))
    grid = [(0, 0)] if F == 1 or not phases or F > max_f else [(py, px) for py in range(F) for px in range(F)]
    out = []
    for py, px in grid:
        keys = _window_keys(_reduce_by(g[py:, px:], F).astype(np.float32))
        if keys is not None:
            out.append((ii, keys, F, (py, px)))
    return out


def _votes(keysets, same_image, cross_image, skip=frozenset()):
    """Pairs of windows with the same key, grouped by image pair and offset in full-resolution pixels:
    {(image a, image b, offset y, offset x): [(y, x) in image a]}. skip: image index pairs (a < b) not compared."""
    if not keysets:
        return {}
    all_k, all_s, all_y, all_x = [], [], [], []
    for si, (_, keys, F, (py, px)) in enumerate(keysets):
        ys, xs = np.nonzero(keys)
        all_k.append(keys[ys, xs])
        all_s.append(np.full(ys.size, si, dtype=np.int32))
        all_y.append((ys * F + py).astype(np.int32))
        all_x.append((xs * F + px).astype(np.int32))
    K = np.concatenate(all_k)
    S, Y, X = np.concatenate(all_s), np.concatenate(all_y), np.concatenate(all_x)
    order = np.argsort(K, kind="stable")
    K, S, Y, X = K[order], S[order], Y[order], X[order]
    bounds = np.flatnonzero(np.diff(K)) + 1
    starts = np.concatenate([[0], bounds])
    ends = np.concatenate([bounds, [K.size]])
    sizes = ends - starts
    # a key held by many windows is a common texture, not a copy; a window's keys at the reduction phases of one image
    # are often equal, so the limit grows with the phases per image
    sel = (sizes >= 2) & (sizes <= 12 * max(Counter(k[0] for k in keysets).values()))
    img = [k[0] for k in keysets]
    fac = [k[2] for k in keysets]
    phase0 = [k[3] == (0, 0) for k in keysets]
    votes = defaultdict(list)
    for s0, e0 in zip(starts[sel], ends[sel]):
        for a in range(s0, e0):
            for b in range(a + 1, e0):
                sa, sb = int(S[a]), int(S[b])
                ia, ib = img[sa], img[sb]
                if (ia == ib and not same_image) or (ia != ib and not cross_image) or fac[sa] != fac[sb]:
                    continue
                if skip and (min(ia, ib), max(ia, ib)) in skip:
                    continue
                if ia != ib and not phase0[sb if ia < ib else sa]:
                    continue      # between images, the phases of the first image against phase 0 of the second
                ya, xa, yb, xb = int(Y[a]), int(X[a]), int(Y[b]), int(X[b])
                if (ia, ya, xa) > (ib, yb, xb):
                    ia, ya, xa, ib, yb, xb = ib, yb, xb, ia, ya, xa
                dy, dx = yb - ya, xb - xa
                if ia == ib and max(abs(dy), abs(dx)) < BLOCK * fac[sa]:
                    continue
                votes[(ia, ib, dy, dx, fac[sa])].append((ya, xa))
        if len(votes) > 2_000_000:
            break
    return votes


def _confirmed_regions(votes, names, full, deadline):
    found = []
    for (ia, ib, dy, dx, F), pts in sorted(votes.items(), key=lambda kv: -len(kv[1])):
        if len(pts) < REGION_MIN_PAIRS or time.monotonic() > deadline:
            break
        na, nb = names[ia], names[ib]
        pts = np.array(pts)
        r = _confirm_region(full(na), full(nb), pts, dy, dx, BLOCK * F)
        if r is None:
            continue
        y0, x0 = pts.min(axis=0)
        y1, x1 = pts.max(axis=0) + BLOCK * F
        box = [int(x0), int(y0), int(x1), int(y1)]
        kind = "copy_move" if ia == ib else "shared"
        extra = {}
        if kind == "shared":
            frames = _frames_overlap(full(na), full(nb), dy, dx, BLOCK * F)
            if frames:
                # the frames overlap at facing borders: tiles of one scan (info), or, shifted by less than a tenth of
                # a side, almost the same field under two names (stays a warn)
                kind = "tile_overlap" if frames["shift"] >= TILE_MIN_SHIFT else "same_field"
                extra = {"offset_px": [int(dx), int(dy)], "overlap_share": frames["share"]}
        found.append({"kind": kind, "files": sorted({na, nb}), "a": na, "b": nb, "box_a": box,
                      "box_b": [int(x0 + dx), int(y0 + dy), int(x1 + dx), int(y1 + dy)],
                      "windows": int(len(pts)), "fine_grain_r": round(r, 3), **extra})
    return found


def _frames_overlap(ga, gb, dy, dx, P):
    """For a region shared at offset (dy, dx) (b[y + dy, x + dx] = a[y, x]): is it the overlap of two frames, i.e. does
    the whole strip where the frames overlap (it touches facing borders of the two images by construction), not just
    the matched windows, carry the same pixels? Patches on a grid over the strip are compared, flat ones left out. A
    region pasted inside an image leaves the rest of the strip different. Returns None, or {"shift": the larger shift
    as a share of the side, "share": the overlap's share of the smaller image}."""
    ha, wa = ga.shape
    hb, wb = gb.shape
    if dx == 0 and dy == 0:
        return None
    ix0, ix1, iy0, iy1 = max(0, -dx), min(wa, wb - dx), max(0, -dy), min(ha, hb - dy)
    if ix1 - ix0 < P or iy1 - iy0 < P:
        return None
    rng_a = float(np.percentile(ga, 99.5) - np.percentile(ga, 0.5)) or 1.0
    noise = max(min(_noise_sigma(ga), _noise_sigma(gb)), 1e-3 * rng_a, 1e-12)
    ys = np.linspace(iy0, iy1 - P, max(2, min(8, (iy1 - iy0) // P))).astype(int)
    xs = np.linspace(ix0, ix1 - P, max(2, min(8, (ix1 - ix0) // P))).astype(int)
    textured = same = 0
    for y in ys:
        for x in xs:
            wa_ = ga[y:y + P, x:x + P]
            if float(wa_.std()) < max(noise, 0.01 * rng_a):
                continue      # flat background (glass, saturated) matches anything
            textured += 1
            same += _affine_resid(wa_, gb[y + dy:y + dy + P, x + dx:x + dx + P]) <= REGION_NOISE_FRAC * noise
    if textured < 3 or same < TILE_MATCH * textured:
        return None
    return {"shift": round(max(abs(dx) / min(wa, wb), abs(dy) / min(ha, hb)), 3),
            "share": round((ix1 - ix0) * (iy1 - iy0) / min(ha * wa, hb * wb), 3)}


def _one_per_pair(found):
    """One finding per image pair: the largest region, with up to five others listed."""
    best = {}
    for f in sorted(found, key=lambda d: -d["windows"]):
        best.setdefault((f["a"], f["b"], f["kind"]), []).append(f)
    out = []
    for regions in best.values():
        f = dict(regions[0])
        f["more_regions"] = [{"box_a": r["box_a"], "box_b": r["box_b"], "windows": r["windows"]}
                             for r in regions[1:6]]
        out.append(f)
    return out


def _copy_move(name, g, deadline, phases=True):
    """Repeated regions inside one image, at up to COPY_MOVE_SIDE pixels a side (with phases, all reduction phases
    when the image is at most twice that)."""
    votes = _votes(_keysets(0, g, COPY_MOVE_SIDE, phases), same_image=True, cross_image=False)
    return _confirmed_regions(votes, [name], lambda _: g, deadline)


def _box_sums(m, bh, bw):
    """Sums of m over every bh x bw window (by top-left corner)."""
    c = np.zeros((m.shape[0] + 1, m.shape[1] + 1), dtype=np.int64)
    c[1:, 1:] = m.astype(np.int64).cumsum(0).cumsum(1)
    return c[bh:, bw:] - c[:-bh, bw:] - c[bh:, :-bw] + c[:-bh, :-bw]


def _exact_window_hashes(g):
    """(hashes, informative) for every BLOCK x BLOCK window (stride 1, by top-left corner): a 64-bit hash of its exact
    pixel values, the same wherever the window sits, and whether its pixels change between neighbours often enough
    that an identical window elsewhere cannot be chance (camera noise, texture: yes; flat, saturated or blank
    background, a few specks on black: no). None for images too small or too large."""
    B = BLOCK
    h, w = g.shape
    if h < 2 * B or w < 2 * B or h * w > EXACT_MAX_PIXELS:
        return None
    g = np.ascontiguousarray(g, dtype=np.float32)
    u = g.view(np.uint32).astype(np.uint64)
    M = 2 ** 64
    a_, b_ = 0x100000001B3, 0xC2B2AE3D27D4EB4F                        # odd, so invertible modulo 2^64

    def powers(base, n):
        return np.array([pow(base, k, M) for k in range(n)], dtype=np.uint64) if n < 64 else \
            np.concatenate([[np.uint64(1)], np.cumprod(np.full(n - 1, base, dtype=np.uint64))]).astype(np.uint64)
    with np.errstate(over="ignore"):
        u = (u ^ (u >> np.uint64(16))) * np.uint64(0x9E3779B97F4A7C15)
        u ^= u >> np.uint64(29)
        wgt = u * powers(a_, h)[:, None] * powers(b_, w)[None, :]
        c = np.zeros((h + 1, w + 1), dtype=np.uint64)
        c[1:, 1:] = wgt.cumsum(0).cumsum(1)
        win = c[B:, B:] - c[:-B, B:] - c[B:, :-B] + c[:-B, :-B]
        hashes = win * powers(pow(a_, -1, M), h - B + 1)[:, None] * powers(pow(b_, -1, M), w - B + 1)[None, :]
    need = EXACT_CHANGE * B * (B - 1)
    informative = (_box_sums(g[:, 1:] != g[:, :-1], B, B - 1) >= need) & \
        (_box_sums(g[1:, :] != g[:-1, :], B - 1, B) >= need)
    return hashes, informative


def _equal_pairs(keys):
    """Pairs of entries with the same key: (i, j) index arrays (runs of up to 8 equal keys; longer runs are a pattern
    that repeats, not a copy)."""
    order = np.argsort(keys)
    k = keys[order]
    bounds = np.flatnonzero(np.diff(k)) + 1
    starts = np.concatenate([[0], bounds])
    sizes = np.diff(np.concatenate([starts, [k.size]]))
    ii, jj = [], []
    for size in range(2, 9):
        st = starts[sizes == size]
        for a in range(size):
            for b in range(a + 1, size):
                ii.append(order[st + a])
                jj.append(order[st + b])
    if not ii:
        return np.zeros(0, int), np.zeros(0, int)
    return np.concatenate(ii), np.concatenate(jj)


def _exact_votes(pairs, groups, ys, xs, same_image, skip=frozenset()):
    i, j = pairs
    gi, gj = groups[i], groups[j]
    keep = (gi == gj) if same_image else (gi != gj)
    i, j, gi, gj = i[keep], j[keep], gi[keep], gj[keep]
    swap = (gi > gj) | ((gi == gj) & ((ys[i] > ys[j]) | ((ys[i] == ys[j]) & (xs[i] > xs[j]))))
    i, j = np.where(swap, j, i), np.where(swap, i, j)
    votes = defaultdict(list)
    for a, b in zip(i.tolist(), j.tolist()):
        ia, ib = int(groups[a]), int(groups[b])
        if skip and (ia, ib) in skip:
            continue
        dy, dx = int(ys[b] - ys[a]), int(xs[b] - xs[a])
        if ia == ib and max(abs(dy), abs(dx)) < BLOCK:
            continue
        votes[(ia, ib, dy, dx)].append((int(ys[a]), int(xs[a])))
        if len(votes) > 200_000:
            break
    return votes


def _exact_found(votes, names, full, min_windows, deadline):
    """Candidates whose windows are pixel-for-pixel equal at the offset (hash collisions are dropped)."""
    found = []
    B = BLOCK
    for (ia, ib, dy, dx), pts in sorted(votes.items(), key=lambda kv: -len(kv[1])):
        if len(pts) < min_windows or time.monotonic() > deadline or len(found) >= 50:
            break
        ga, gb = full(names[ia]), full(names[ib])
        pts = np.array(pts)
        ok = [np.array_equal(ga[y:y + B, x:x + B], gb[y + dy:y + dy + B, x + dx:x + dx + B])
              for y, x in pts[np.linspace(0, len(pts) - 1, min(len(pts), 20)).astype(int)]]
        if not all(ok):
            continue
        y0, x0 = pts.min(axis=0)
        y1, x1 = pts.max(axis=0) + B
        box = [int(x0), int(y0), int(x1), int(y1)]
        kind, extra = ("copy_move", {}) if ia == ib else ("shared", {})
        if kind == "shared":
            frames = _frames_overlap(ga, gb, dy, dx, B)
            if frames:
                kind = "tile_overlap" if frames["shift"] >= TILE_MIN_SHIFT else "same_field"
                extra = {"offset_px": [int(dx), int(dy)], "overlap_share": frames["share"]}
        found.append({"kind": kind, "files": sorted({names[ia], names[ib]}), "a": names[ia], "b": names[ib],
                      "box_a": box, "box_b": [int(x0 + dx), int(y0 + dy), int(x1 + dx), int(y1 + dy)],
                      "windows": int(len(pts)), "fine_grain_r": 1.0, "exact": True, **extra})
    return found


def _exact_copy_move(name, g, deadline, hh=None):
    """Regions repeated with the same pixel values inside one image, at full resolution: a copy that was not resampled
    or rescaled, found whatever the texture (background noise of a nearly empty field, sparse nuclei), as long as the
    copied pixels change from neighbour to neighbour. hh: _exact_window_hashes(g) if computed already."""
    hh = _exact_window_hashes(g) if hh is None else hh
    if hh is None:
        return []
    hashes, inf = hh
    ys, xs = np.nonzero(inf & (hashes % np.uint64(EXACT_SAMPLE_SAME) == 0))
    if ys.size < 2:
        return []
    keys = hashes[ys, xs]
    groups = np.zeros(ys.size, dtype=np.int32)
    votes = _exact_votes(_equal_pairs(keys), groups, ys, xs, same_image=True)
    return _exact_found(votes, [name], lambda _: g, EXACT_MIN_WINDOWS, deadline)


def _exact_keys(ii, g, hh=None):
    """The windows of image ii kept for the exact between-image check: informative windows whose hash is 0 modulo
    EXACT_SAMPLE (the same content is kept in every image). Returns (image index, hashes, y, x) or None."""
    hh = _exact_window_hashes(g) if hh is None else hh
    if hh is None:
        return None
    hashes, inf = hh
    sel = inf & (hashes % np.uint64(EXACT_SAMPLE) == 0)
    ys, xs = np.nonzero(sel)
    return ii, hashes[ys, xs], ys.astype(np.int32), xs.astype(np.int32)


def _exact_shared(keys, names, full, deadline, skip=frozenset()):
    """Regions with the same pixel values in two images (from _exact_keys of each)."""
    keys = [k for k in keys if k is not None and k[1].size]
    if len(keys) < 2:
        return []
    hs = np.concatenate([k[1] for k in keys])
    groups = np.concatenate([np.full(k[1].size, k[0], dtype=np.int32) for k in keys])
    ys = np.concatenate([k[2] for k in keys])
    xs = np.concatenate([k[3] for k in keys])
    votes = _exact_votes(_equal_pairs(hs), groups, ys, xs, same_image=False, skip=skip)
    return _exact_found(votes, names, full, EXACT_MIN_SHARED, deadline)


def _shared_regions(imgs, full, deadline, channels=frozenset(), keysets=None):
    """Regions shared between images (images reduced to IMAGE_SIDE). keysets: computed at full resolution while the
    images were read (_cross_keysets), with all reduction phases for the images the budget allowed, so copies not
    aligned to the reduction grid match; without them, keys of the kept images, copies aligned to the grid only.
    Images of one field (channels, planes: pairs of names) are not compared."""
    if keysets is None:
        keysets = []
        for ii, (_, _, g, f) in enumerate(imgs):
            if time.monotonic() > deadline:
                break
            for k in _keysets(ii, g, IMAGE_SIDE, phases=False):
                keysets.append((k[0], k[1], k[2] * f, k[3]))
    names = [n for n, _, _, _ in imgs]
    skip = {(i, j) for i in range(len(names)) for j in range(i + 1, len(names))
            if tuple(sorted((names[i], names[j]))) in channels}
    votes = _votes(keysets, same_image=False, cross_image=True, skip=skip)
    return _confirmed_regions(votes, names, full, deadline)


def _cross_keysets(ii, g, n_phased):
    """Keys of image ii (full resolution) for the between-image check: every reduction phase while fewer than
    CROSS_PHASE_KEYSETS phased keysets exist (a pair needs only its first image phased), phase 0 after."""
    F = max(1, int(math.ceil(max(g.shape) / IMAGE_SIDE)))
    phases = 1 < F <= 4 and n_phased + F * F <= CROSS_PHASE_KEYSETS
    return _keysets(ii, g, IMAGE_SIDE, phases=phases, max_f=4)


def _confirm_region(ga, gb, pts, dy, dx, P):
    """Full-resolution check of a candidate: P x P patches of image a at the matched windows and of image b at the
    offset. A copy carries its noise, so the patches agree to well within the noise once a brightness/contrast change
    is allowed for; similar shapes with their own noise (bands, cells) do not. Returns the fine-grain r or None."""
    sample = pts[np.linspace(0, len(pts) - 1, min(len(pts), 20)).astype(int)]
    rng_a = float(np.percentile(ga, 99.5) - np.percentile(ga, 0.5)) or 1.0
    noise = max(min(_noise_sigma(ga), _noise_sigma(gb)), 1e-3 * rng_a, 1e-12)
    resid, rs = [], []
    for ya, xa in sample:
        if ya + dy < 0 or xa + dx < 0:
            continue
        wa = ga[ya:ya + P, xa:xa + P]
        wb = gb[ya + dy:ya + dy + P, xa + dx:xa + dx + P]
        if wa.shape == wb.shape == (P, P):
            resid.append(_affine_resid(wa, wb))
            rs.append(_corr(_resid(wa), _resid(wb)))
    if not resid or float(np.median(resid)) > REGION_NOISE_FRAC * noise:
        return None
    r = float(np.median(rs))
    return r if r >= REGION_RESID_R else None


# ------------------------------------------------------------------ findings
def _box(b):
    return f"x {b[0]}-{b[2]}, y {b[1]}-{b[3]}"


def _findings(cols, rows, plates, digits, reps, consts, grims, near, regions, skipped):
    out = []

    def group(items, key=lambda d: tuple(d["files"])):
        g = defaultdict(list)
        for d in items:
            g[key(d)].append(d)
        return g.items()

    for files, items in group([d for d in cols if d["kind"] == "columns"]):
        shown = "; ".join(f"{d['a']} = {d['b']}" for d in items[:4])
        out.append(Finding("forensics.duplicate_columns", "warn",
                           f"Identical columns of measured values: {shown}" + (" ..." if len(items) > 4 else "")
                           + ". Check whether one was copied from the other; if they are the same measurement under "
                           "two names, use one.", list(files),
                           {"files": list(files), "pairs": items[:20], "n": len(items)}))
    for files, items in group([d for d in cols if d["kind"] == "block"]):
        shown = "; ".join(f"{d['a']} = {d['b']} ({d['cells']} values)" for d in items[:4])
        out.append(Finding("forensics.copied_block", "warn",
                           f"A run of identical values appears twice: {shown}" + (" ..." if len(items) > 4 else "")
                           + ". Measured values rarely repeat in sequence; check whether these cells were pasted "
                           "from elsewhere.", list(files), {"files": list(files), "blocks": items[:20],
                                                            "n": len(items)}))
    for files, items in group(rows):
        shown = "; ".join(" and ".join(d["records"]) + f" ({d['n_values']} values)" for d in items[:4])
        out.append(Finding("forensics.duplicate_rows", "warn",
                           f"Records with different labels carry the same numbers: {shown}"
                           + (" ..." if len(items) > 4 else "") + ". Check whether a row was copied to another sample.",
                           list(files), {"files": list(files), "records": items[:20], "n": len(items)}))
    for files, items in group(plates):
        shown = "; ".join(f"{d['a']} = {d['b']} ({d['cells']} wells)" for d in items[:4])
        out.append(Finding("forensics.plate_block_copied", "warn",
                           f"Wells repeat with identical values: {shown}" + (" ..." if len(items) > 4 else "")
                           + ". Check whether these wells were copied from another part of the plate or another "
                           "plate.", list(files), {"files": list(files), "blocks": items[:20], "n": len(items)}))
    for files, items in group(digits):
        sev = "warn" if any(d["severity"] == "warn" for d in items) else "info"
        shown = "; ".join(f"{d['column']} (n={d['n']}, p={d['p']:.1e})" for d in items[:4])
        out.append(Finding("forensics.terminal_digits", sev,
                           f"{files[0]}: the last digits of measured values are far from uniform: {shown}. "
                           "Check whether these values were typed or edited by hand, or rounded by the software "
                           "in a way the file does not show.", list(files), {"files": list(files), "columns": items}))
    for files, items in group(reps):
        sev = "warn" if any(d["severity"] == "warn" for d in items) else "info"
        shown = "; ".join(f"{d['column']} {', '.join(d['where'][:3])}: {', '.join(d['values'][:3])}"
                          for d in items[:4])
        out.append(Finding("forensics.replicates_too_similar", sev,
                           f"{files[0]}: replicate sets agree more closely than the spread of the other sets "
                           f"makes plausible: {shown}" + (" ..." if len(items) > 4 else "")
                           + ". Check whether these values were measured separately or copied.", list(files),
                           {"files": list(files), "sets": items[:20], "n": len(items)}))
    for files, items in group(consts):
        sev = "warn" if any(d["severity"] == "warn" for d in items) else "info"
        shown = "; ".join(f"{d['column']}: {d['count']} of {d['n']} cells = {d['value']}" for d in items[:4])
        out.append(Finding("forensics.constant_substitution", sev,
                           f"{files[0]}: many cells hold one small value, the column minimum ({shown}). Check "
                           "whether these are values below the detection limit replaced by a constant (such as "
                           "LLOQ/2); if so, treat them as censored, not as measurements.", list(files),
                           {"files": list(files), "columns": items}))
    for files, items in group(grims):
        shown = "; ".join(f"{d['where']}: mean {d['mean']} with n = {d['n']}" for d in items[:4])
        out.append(Finding("forensics.grim_inconsistent", "warn",
                           f"Means of whole-number data that no set of n whole numbers can give (GRIM test): "
                           f"{shown}" + (" ..." if len(items) > 4 else "")
                           + ". Check whether the mean, the n or the rounding is wrong, or the data are not whole "
                           "numbers.", list(files), {"files": list(files), "rows": items[:20], "n": len(items)}))
    for d in near:
        files = d["files"]
        if d["kind"] == "identical" and d.get("channels"):
            out.append(Finding("forensics.duplicate_image", "warn",
                               f"{files[0]} and {files[1]} are two channels or planes of one field but have identical "
                               "pixels. Check whether one was saved in place of the other.", files,
                               {"files": files, **d}))
        elif d["kind"] == "identical":
            out.append(Finding("forensics.duplicate_image", "warn",
                               f"{files[0]} and {files[1]} have identical pixels ({d['how']}), saved as different "
                               "files. Check whether they are one image counted twice.", files,
                               {"files": files, **d}))
        else:
            out.append(Finding("forensics.near_duplicate_image", "warn",
                               f"{files[0]} and {files[1]} look like the same image ({d['how']}; the fine-grain "
                               "noise matches" + (" once their intensity distributions are matched"
                                                  if d.get("intensities_matched") else "")
                               + f", r = {d['fine_grain_r']}). Check whether one is a re-saved, re-scaled, "
                               "lower-bit-depth or flipped copy of the other.", files, {"files": files, **d}))
    for d in regions:
        files = d["files"]
        if d["kind"] == "tile_overlap":
            out.append(Finding("forensics.tile_overlap", "info",
                               f"{d['a']} and {d['b']} overlap: the strip at {_box(d['box_a'])} of {d['a']} is the "
                               f"strip at {_box(d['box_b'])} of {d['b']} (pixels), at their facing borders. This "
                               "looks like neighbouring tiles of one scan, not a copy; if objects are counted per "
                               "area, count the overlap once.", files, {"files": files, **d}))
        elif d["kind"] == "same_field":
            out.append(Finding("forensics.region_shared", "warn",
                               f"{d['a']} and {d['b']} show almost the same field: the content of {d['a']} "
                               f"appears in {d['b']} moved by {d['offset_px'][0]}, {d['offset_px'][1]} pixels (x, y), "
                               f"and the overlap, {round(100 * d['overlap_share'])}% of the image, has the same "
                               "pixels. If they are tiles of one scan, this area is counted twice; if they are meant "
                               "to be different fields or samples, check whether one image was used twice.", files,
                               {"files": files, **d}))
        elif d["kind"] == "copy_move":
            out.append(Finding("forensics.copy_move", "warn",
                               f"{d['a']}: the region at {_box(d['box_a'])} repeats at {_box(d['box_b'])} "
                               f"(pixels, fine-grain noise r = {d['fine_grain_r']}). Check whether part of the image "
                               "was copied over another part.", files, {"files": files, **d}))
        else:
            out.append(Finding("forensics.region_shared", "warn",
                               f"The region of {d['a']} at {_box(d['box_a'])} repeats in {d['b']} at "
                               f"{_box(d['box_b'])} (pixels, fine-grain noise r = {d['fine_grain_r']}). Check "
                               "whether the two images overlap (the same field imaged twice) or one was copied into "
                               "the other.", files, {"files": files, **d}))
    return out


# ------------------------------------------------------------------ entry points
def scan(data_dir, files=None, sheet_text="", time_budget=TIME_BUDGET_S, report=None):
    """All checks over the data files (relative names under data_dir; default: the folder's own data files).
    report: optional dict filled with what was checked and skipped."""
    data_dir = Path(data_dir)
    if files is None:
        from .datafiles import data_files
        files = [str(p.relative_to(data_dir)) for p in data_files(data_dir)]
    t0 = time.monotonic()
    tables, imgs, skipped, paths, regions, not_checked, cross, exact = [], [], [], {}, [], [], [], []
    for name in sorted(files):
        p = data_dir / name
        suf = p.suffix.lower()
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if suf in TABLE_SUFFIXES:
            if size > MAX_TABLE_BYTES or size == 0:
                skipped.append(name)
                continue
            try:
                grid, trunc = _read_grid(p)
            except Exception:  # noqa: BLE001 - an unreadable or non-table file is the loaders' business
                continue
            if suf == ".txt" and sum(1 for r in grid[:50] if len(r) >= 3) < 5:
                continue      # prose, not a table
            tables.append(_parse_table(name, grid, trunc))
    for name in sorted(files):
        p = data_dir / name
        if p.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        if len(imgs) >= MAX_IMAGES_HASH or time.monotonic() - t0 > time_budget:
            skipped.append(name)
            continue
        try:
            if p.stat().st_size > MAX_IMAGE_BYTES:
                skipped.append(name)
                continue
            g = _gray(p)
            if g.ndim != 2 or min(g.shape) < 16:
                continue
            small, f = _reduce(g, KEEP_SIDE)
            imgs.append((name, _sha(p), small.astype(np.float32), f))
            paths[name] = p
            hh = _exact_window_hashes(g) if len(imgs) <= MAX_IMAGES_REGIONS else None
            if len(imgs) <= MAX_IMAGES_REGIONS:
                cross += _cross_keysets(len(imgs) - 1, g, sum(1 for k in cross if k[3] != (0, 0)))
                exact.append(_exact_keys(len(imgs) - 1, g, hh))
            spent = time.monotonic() - t0
            if len(imgs) <= MAX_IMAGES_REGIONS and spent < COPY_MOVE_BUDGET_S:
                # all reduction phases while time allows (finds copies not aligned to the grid), then one phase
                regions += _one_per_pair(_copy_move(name, g, t0 + time_budget, phases=spent < COPY_MOVE_BUDGET_S / 2)
                                         + _exact_copy_move(name, g, t0 + time_budget, hh))
            else:
                not_checked.append(name)
        except Exception:  # noqa: BLE001 - unreadable images are reported by the image loaders
            continue
    cols = _column_checks(tables)
    rows = _row_checks(tables)
    plates = _plate_checks(tables)
    digits = _terminal_digits(tables)
    reps = _replicate_checks(tables)
    consts = _constant_checks(tables, sheet_text)
    grims = _grim_checks(tables)
    full = _Full(paths)
    channels = _channel_pairs([n for n, _, _, _ in imgs])
    near = _near_duplicates(imgs, full, channels) if len(imgs) >= 2 else []
    deadline = t0 + time_budget
    region_imgs = imgs[:MAX_IMAGES_REGIONS]
    if len(region_imgs) >= 2:
        names = [n for n, _, _, _ in region_imgs]
        skip = {(i, j) for i in range(len(names)) for j in range(i + 1, len(names))
                if tuple(sorted((names[i], names[j]))) in channels}
        regions += _one_per_pair(_shared_regions(region_imgs, full, deadline, channels, cross)
                                 + _exact_shared(exact, names, full, deadline, skip))
    # the same image twice is a duplicate-image finding (byte copies: intake.duplicate_file), not a shared region
    same = {tuple(sorted(d["files"])) for d in near}
    by_sha = defaultdict(list)
    for name, sha, _, _ in imgs:
        by_sha[sha].append(name)
    same |= {tuple(sorted((a, b))) for names in by_sha.values() for a in names for b in names if a < b}
    regions = [d for d in regions if not (d["kind"] in ("shared", "tile_overlap", "same_field")
                                          and tuple(d["files"]) in same)]
    if report is not None:
        report.update({"tables": len(tables), "images": len(imgs), "skipped": skipped,
                       "copy_move_not_checked": not_checked, "same_field_pairs_not_compared": len(channels),
                       "seconds": round(time.monotonic() - t0, 2)})
    return _findings(cols, rows, plates, digits, reps, consts, grims, near, regions, skipped)


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _signature(ws):
    sig = []
    for name in ws.file_names():
        p = ws.data_dir / name
        if p.suffix.lower() in TABLE_SUFFIXES | IMAGE_SUFFIXES:
            try:
                st = p.stat()
            except OSError:
                continue
            sig.append((name, st.st_size, st.st_mtime_ns))
    return tuple(sig)


def _covered(f, assay_sets):
    names = {str(s) for s in f.samples}
    return any(names <= c or {_stem(s) for s in names} <= {_stem(x) for x in c} for c in assay_sets)


def _stem(name):
    st = Path(str(name)).name
    for suf in (".ome.tiff", ".ome.tif", ".tiff", ".tif", ".png", ".jpeg", ".jpg"):
        if st.lower().endswith(suf):
            return st[: -len(suf)]
    return Path(st).stem


def scan_ws(ws):
    """scan() on the workspace's data files, once while they are unchanged. An assay's own finding on the same problem
    (duplicate images, duplicate omics samples) supersedes the forensics one raised at preflight, before the files were
    loaded: that is dropped from the log, its acknowledgment carried over."""
    sig = _signature(ws)
    cache = ws.__dict__.get("_forensics")
    if cache is None or cache[0] != sig:
        info = {}
        try:
            found = scan(ws.data_dir, [s[0] for s in sig], getattr(ws, "sheet_text", "") or "", report=info)
        except Exception as e:  # noqa: BLE001 - a screen that fails must not stop the analysis
            found, info = [], {"error": f"{type(e).__name__}: {e}"}
        ws.__dict__["_forensics"] = (sig, found, info)
        cache = ws.__dict__["_forensics"]
    found = cache[1]
    log = ws.findings
    assay = [f for f in log.items if not f.code.startswith(("forensics.", "intake."))
             and f.code.endswith(("duplicate_image", "duplicate_stack", "duplicate_samples"))]
    for f in [g for g in log.items if g.code.startswith("forensics.") and _superseded(g, assay)]:
        how = log.acknowledged.pop(log.key(f), None)
        cover = _superseded(f, assay)
        if how and log.key(cover) not in log.acknowledged:
            log.acknowledged[log.key(cover)] = how
        log.items.remove(f)
    return [f for f in found if not _superseded(f, assay)]


def _superseded(f, assay):
    """The assay finding that already reports this problem: an assay's duplicate-image finding on the same files, or
    its duplicate-samples finding on the two columns (bulk RNA-seq and proteomics samples). None if there is none."""
    if f.code == "forensics.duplicate_image":
        for a in assay:
            if a.code.endswith(("duplicate_image", "duplicate_stack")) and _covered(f, [set(map(str, a.samples))]):
                return a
    if f.code == "forensics.duplicate_columns":
        pairs = f.evidence.get("pairs") or []
        for a in assay:
            if not a.code.endswith("duplicate_samples") or len(a.samples) != 2:
                continue
            x, y = (str(v) for v in a.samples)
            if pairs and all((x in p.get("col_a", "") and y in p.get("col_b", "")) or
                             (y in p.get("col_a", "") and x in p.get("col_b", "")) for p in pairs):
                return a
    return None


def verify_hook(ws):
    if not getattr(ws, "data_dir", None):
        return []
    return scan_ws(ws)


def _register():
    from . import verifier
    if verify_hook not in verifier.VERIFY_HOOKS:
        verifier.VERIFY_HOOKS.append(verify_hook)


_register()
