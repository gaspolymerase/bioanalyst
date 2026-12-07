"""The experiment page's overview: what an experiment folder holds, in a few facts a scientist reads at a glance.

Everything here is deterministic: read from the folder's files, detect.py's findings and the experiment sheet. A fact
the files and the sheet do not give is "Not stated", never guessed. No model is involved.

    overview(folder, assay=None, sheet_name=None) -> {title, date, title_source, question, assay, detected, confidence,
                                                     why, facts, plate, files, sheet_html, supported}
    sheet_title(text, folder_name) -> {title, date, source}       the first heading (a dated parenthetical is the date)
    sheet_question(text) -> str | None                            the sheet's "Question:" paragraph
    render_sheet(text) -> html                                    the sheet without its title and question, as HTML
    why_words(det, assay) -> str                                  why the assay was detected, in plain words
    glance(assay, det, folder, sheet_text) -> [fact]              {key, label, value, detail, missing}
    plate_by_role(folder, assay, det, sheet_text) -> {rows, cols, size, wells, legend, source, n_plates} | None
    file_groups(folder, det, sheet_name) -> [{group, label, files: [{name, bytes, role, icon, preview, dir}]}]

The result is cached until a file in the folder (or the assay asked for) changes.
"""

import csv
import io
import re
import statistics
from collections import Counter
from pathlib import Path

NOT_STATED = "Not stated"
SHEET_NAMES = ("experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "readme.md")
NOTE_SUFFIXES = {".md", ".markdown", ".txt", ".pdf", ".docx", ".rtf"}
# the names the page uses for each assay (the assay picker's tiles); detect.ASSAY_LABEL keeps the long ones
ASSAY_NAME = {"flow": "Flow cytometry", "elisa": "ELISA", "platereader": "Plate reader", "qpcr": "qPCR",
              "westernblot": "Western blot", "gel": "DNA gel", "if": "Immunofluorescence", "ihc": "Brightfield IHC",
              "ihc3d": "3-D z-stacks", "scrna": "Single-cell RNA-seq", "bulkrna": "Bulk RNA-seq",
              "proteomics": "Proteomics", "multiplex": "Multiplex immunoassay", "survival": "Survival, tumour growth",
              "calcium": "Calcium imaging", "other": "Something else"}
PLATE_ASSAYS = ("elisa", "platereader", "qpcr", "multiplex")
IMAGE_ASSAYS = ("if", "ihc", "westernblot", "gel", "ihc3d", "calcium")
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE_RE = re.compile(rf"\b(\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\s+{MONTH}\s+\d{{4}}|{MONTH}\s+\d{{1,2}},?\s+\d{{4}}|"
                     r"(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{4}|"
                     r"\d{1,2}/\d{1,2}/\d{4})\b", re.I)
NUMBER_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                           "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
REPLICATE = {1: "single wells", 2: "in duplicate", 3: "in triplicate", 4: "in quadruplicate"}
UNIT_RE = re.compile(r"(?<![\w/])(pg/ml|ng/ml|µg/ml|ug/ml|mg/ml|g/l|u/ml|iu/ml|miu/ml|pm|nm|µm|um|mm)(?![\w/])", re.I)
UNIT_SHOW = {"pg/ml": "pg/mL", "ng/ml": "ng/mL", "µg/ml": "µg/mL", "ug/ml": "µg/mL", "mg/ml": "mg/mL", "g/l": "g/L",
             "u/ml": "U/mL", "iu/ml": "IU/mL", "miu/ml": "mIU/mL", "pm": "pM", "nm": "nM", "µm": "µM", "um": "µM",
             "mm": "mM"}
READERS = ("SoftMax Pro", "Gen5", "SkanIt", "Magellan", "i-control", "SparkControl", "MARS", "MicroWin", "SpectraMax",
           "Synergy", "CLARIOstar", "PHERAstar", "FLUOstar", "EnVision", "EnSpire", "GloMax", "VICTOR", "Varioskan",
           "Infinite", "Cytation", "xPONENT", "Bio-Plex Manager", "MSD Discovery Workbench", "QuantStudio",
           "CFX Maestro", "LightCycler", "StepOnePlus", "Rotor-Gene")
KITS = ("CellTiter-Glo", "CellTiter-Blue", "CellTiter 96", "alamarBlue", "resazurin", "MTT", "MTS", "XTT", "BCA",
        "Bradford", "Dual-Luciferase", "Dual-Glo", "Nano-Glo", "ONE-Glo", "Caspase-Glo", "LDH", "Pierce")
FLUOR = re.compile(r"\s+(fitc|pe|apc|percp(?:-cy5\.5)?|pe-cy\d(?:\.\d)?|apc-cy\d|bv\d{3}|buv\d{3}|af\d{3}|alexa\s*\d{3}|"
                   r"pacific\s+blue|v450|v500|bb\d{3}|cy\d(?:\.\d)?|gfp|yfp|rfp)$", re.I)
CONDITION_COLS = ("disease", "condition", "group", "treatment", "genotype", "status", "stim", "stimulation", "diagnosis",
                  "phenotype", "cohort")
KEY_ROLES = ("standard", "sample", "control", "blank")
ROLE_LABEL = {"standard": "Standards", "sample": "Samples", "control": "Controls", "blank": "Blanks"}
_CACHE: dict = {}


# ------------------------------------------------------------------ small helpers
def fact(key, label, value=None, detail=None):
    """One fact: a missing value is "Not stated" (and says so), never a guess."""
    if value in (None, "", []):
        return {"key": key, "label": label, "value": NOT_STATED, "detail": detail, "missing": True}
    return {"key": key, "label": label, "value": str(value), "detail": detail or None, "missing": False}


def plural(n, word, many=None):
    return f"{n:,} {word if n == 1 else (many or word + 's')}"


def join_and(parts):
    """"a, b and c"; "a, b and c, and d" when an earlier part is itself a list."""
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    sep = ", and " if any(" and " in p for p in parts[:-1]) else " and "
    return ", ".join(parts[:-1]) + sep + parts[-1]


def _mid(name):
    """An assay's name inside a sentence: "flow cytometry", but "ELISA", "qPCR", "DNA gel"."""
    return name if not name or name[:2].isupper() or name[0].islower() or not name[0].isalpha() else name[0].lower() + name[1:]


def num(v):
    """3000 -> 3,000; 46.875 -> 46.9; 0.025 -> 0.025 (what a scientist would write on the bench)."""
    v = float(v)
    if v == 0:
        return "0"
    if abs(v) >= 100:
        return f"{round(v):,}"
    return f"{float(f'{v:.3g}'):g}"


def _natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def compress(labels, limit=6):
    """Labels as a scientist writes them: "s1–s8, P1–P15 and Control" (runs of numbered labels joined)."""
    groups, plain, order = {}, [], []
    for lab in labels:
        m = re.match(r"^(.*?)(\d+)$", str(lab))
        if m:
            if m.group(1) not in groups:
                order.append(m.group(1))
            groups.setdefault(m.group(1), {})[int(m.group(2))] = str(lab)
        else:
            plain.append(str(lab))
    parts = []
    for pre in order:
        nums = sorted(groups[pre])
        start = prev = nums[0]
        for n in nums[1:] + [None]:
            if n is not None and n == prev + 1:
                prev = n
                continue
            a, b = groups[pre][start], groups[pre][prev]
            parts += [a] if start == prev else ([a, b] if prev == start + 1 else [f"{a}–{b}"])
            if n is not None:
                start = prev = n
    parts += plain
    if len(parts) > limit:
        return ", ".join(parts[:limit - 1]) + f" and {len(parts) - limit + 1} more"
    return join_and(parts)


def replicate_word(counts):
    counts = [c for c in counts if c]
    if not counts:
        return None
    if len(set(counts)) == 1:
        return REPLICATE.get(counts[0], f"{counts[0]} wells each")
    return f"{min(counts)}–{max(counts)} wells each"


def _count_word(s):
    s = s.strip().lower()
    return int(s) if s.isdigit() else NUMBER_WORDS.get(s)


def _strip_md(s):
    return re.sub(r"[`*_]{1,2}", "", s).strip()


def _read_text(p, limit=200_000):
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def _sheet_path(folder, sheet_name=None):
    f = Path(folder)
    if sheet_name and (f / sheet_name).is_file():
        return f / sheet_name
    try:
        return next((p for p in sorted(f.iterdir()) if p.is_file() and p.name.lower() in SHEET_NAMES), None)
    except OSError:
        return None


# ------------------------------------------------------------------ the sheet: title, date, question, text
def _date_line(text):
    for line in text.splitlines()[:60]:
        m = re.match(r"^\s*(?:[-*]\s*)?(?:\*\*|__)?date(?: of (?:the )?(?:experiment|run))?(?:\*\*|__)?\s*[:=]\s*(.+)$",
                     line, re.I)
        if m and m.group(1).strip():
            return _strip_md(m.group(1))
    return None


def sheet_title(text, folder_name):
    """The sheet's first heading (or a YAML title:) is the page's title; a parenthetical at its end that holds a date
    ("SoftMax Pro run of 18 Sept 2009") is the experiment's date line instead. Without a heading: the folder's name."""
    for line in (text or "").splitlines()[:60]:
        s = line.strip()
        m = re.match(r"^#{1,6}\s+(.+)$", s) or re.match(r"^title\s*:\s*['\"]?(.+?)['\"]?$", s, re.I)
        if not m:
            continue
        head = _strip_md(m.group(1).rstrip("#").strip())
        if not head:
            continue
        date = None
        par = re.match(r"^(.*\S)\s*\(([^()]*)\)\s*$", head)
        if par and DATE_RE.search(par.group(2)):
            head, date = par.group(1).rstrip(" ,;:-–—"), par.group(2).strip()
        return {"title": head, "date": date or _date_line(text), "source": "sheet"}
    return {"title": folder_name, "date": _date_line(text or ""), "source": "folder"}


_Q = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|__)?(?:the\s+)?(?:research\s+|scientific\s+|main\s+)?questions?(?:\*\*|__)?\s*"
                r"[:：]\s*(?:\*\*|__)?\s*(.*)$", re.I)
_LABELLED = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?[A-Z][\w /()-]{0,40}(?:\*\*)?\s*:\s")


def sheet_question(text):
    """The question the sheet asks: a "Question:" paragraph (lines up to the next blank line, heading, list item or
    labelled line), or the paragraph under a "## Question" heading. None when the sheet asks none."""
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        m = _Q.match(line)
        head = re.match(r"^\s*#{1,6}\s*(?:the\s+)?(?:research\s+)?questions?\s*$", line, re.I)
        if not m and not head:
            continue
        para = [m.group(1).strip()] if m else []
        for nxt in lines[i + 1:]:
            if not nxt.strip():
                if para and any(para):
                    break
                continue
            if nxt.lstrip().startswith(("#", "- ", "* ")) or _LABELLED.match(nxt):
                break
            para.append(nxt.strip())
        q = _strip_md(" ".join(p for p in para if p))
        if q:
            return q[0].upper() + q[1:]
    return None


def render_sheet(text):
    """The sheet as HTML for reading: its title (the page's heading) and its question (shown above it) are left out;
    a "Report ..." paragraph gets a small "Report" label. Raw HTML in the sheet is escaped (web.md_to_html)."""
    from .web import md_to_html
    lines = (text or "").splitlines()
    out, skip_q, dropped_title = [], False, False
    for line in lines:
        if not dropped_title and re.match(r"^#{1,6}\s+\S", line.strip()):
            dropped_title = True
            continue
        if _Q.match(line):
            skip_q = True
            continue
        if skip_q:
            if line.strip() and not line.lstrip().startswith(("#", "- ", "* ")) and not _LABELLED.match(line):
                continue
            skip_q = False
        out.append(line)
    html = md_to_html("\n".join(out).strip())
    return re.sub(r"<p>Report\s+([a-z])", lambda m: f'<p><span class="xp-lbl">Report</span> {m.group(1).upper()}', html)


# ------------------------------------------------------------------ why this assay, in plain words
SAYS = {"elisa": ("elisa",), "flow": ("flow cytometry", "facs"), "qpcr": ("qpcr", "rt-pcr"), "scrna": ("single-cell", "scrna"),
        "westernblot": ("western", "immunoblot"), "if": ("immunofluorescence",), "ihc": ("ihc", "immunohistochem"),
        "multiplex": ("luminex", "multiplex", "legendplex"), "platereader": ("plate reader", "plate-reader"),
        "calcium": ("calcium imaging", "gcamp"), "survival": ("survival", "tumour growth", "tumor growth"),
        "gel": ("agarose", "gel"), "bulkrna": ("rna-seq", "bulk"), "proteomics": ("proteomics", "maxquant", "dia-nn"),
        "ihc3d": ("z-stack", "3-d", "3d")}


def why_words(det, assay, sheet_text=""):
    """"Why ELISA: 3 plate files, a plate map naming s1–s8, P1–P15 and Control, and the sheet says ELISA"."""
    det = det or {}
    files = det.get("files") or []
    kinds = Counter(f.get("assay") for f in files)
    name = ASSAY_NAME.get(assay, assay or "this")
    parts = []
    if assay in ("elisa", "platereader"):
        n = kinds.get("plate", 0)
        if n:
            parts.append(plural(n, "plate file"))
        maps = [f for f in files if f.get("kind") == "map" and f.get("labels")]
        if maps:
            parts.append("a plate map naming " + compress(_role_order(maps[0]["labels"], sheet_text), limit=5))
    elif assay == "flow":
        n = kinds.get("flow", 0)
        panel = det.get("panel") or {}
        parts.append(plural(n, "FCS file") + (f" with a {len(panel)}-colour panel" if panel else ""))
    elif assay == "scrna":
        sc = next((f for f in files if f.get("assay") == "scrna"), {})
        parts.append(f"a count matrix ({sc.get('name')}" + (f", {sc['cells']:,} cells)" if sc.get("cells") else ")")
                     if sc else "a count matrix")
    elif assay == "qpcr":
        parts.append(plural(kinds.get("qpcr", 0), "qPCR export"))
    elif assay == "multiplex":
        parts.append(plural(kinds.get("multiplex", 0), "multiplex export"))
    elif assay in ("bulkrna", "proteomics"):
        parts.append(plural(kinds.get(assay, 0), "count table" if assay == "bulkrna" else "protein table"))
    elif assay == "survival":
        parts.append(plural(kinds.get("survival", 0), "animal table"))
    elif assay in IMAGE_ASSAYS:
        imgs = [f for f in files if f.get("assay") == "image"]
        movies = sum(1 for f in imgs if f.get("timeseries") == "movie")
        stacks = sum(1 for f in imgs if f.get("zstack") == "stack")
        fl = sum(1 for f in imgs if f.get("kind") == "fluorescence")
        if movies:
            parts.append(plural(movies, "movie") + " with a time axis")
        elif stacks:
            parts.append(plural(stacks, "z-stack"))
        elif fl and assay == "if":
            parts.append(plural(len(imgs), "image") + (", fluorescence" if fl == len(imgs) else f", {fl} fluorescence"))
        else:
            parts.append(plural(len(imgs), "image"))
    elif det.get("evidence"):
        parts.append(det["evidence"][0])
    low = (sheet_text or "").lower()
    votes = det.get("sheet_votes") or {}
    if assay and any(w in low for w in SAYS.get(assay, ())):
        parts.append(f"the sheet says {_mid(name)}")
    elif assay and votes.get(assay):
        parts.append("the sheet's words agree")
    elif votes:
        top = max(votes, key=votes.get)
        if top != assay and votes[top] >= 2:
            parts.append(f"but the sheet's words point to {ASSAY_NAME.get(top, top)}")
    if not parts:
        return f"Nothing in the folder identifies the assay yet; choose {name if assay else 'one'} if you know it."
    return f"Why {name}: {join_and(parts)}."


# ------------------------------------------------------------------ the plate map, by role
def _well_rc(w):
    m = re.match(r"^([A-Za-z]{1,2})\s*0?(\d{1,2})$", str(w or "").strip())
    if not m:
        return None
    letters = m.group(1).upper()
    row = (ord(letters[0]) - 65) if len(letters) == 1 else 26 + (ord(letters[1]) - 65)
    return row, int(m.group(2))


def _row_name(i):
    return chr(65 + i) if i < 26 else "A" + chr(65 + i - 26)


def _standards_table(folder, det):
    """{label: concentration} and the unit, from a standards table (label + conc columns)."""
    for f in (det or {}).get("files") or []:
        if f.get("kind") != "standards":
            continue
        try:
            rows = list(csv.reader(io.StringIO(_read_text(Path(folder) / f["name"]))))
        except csv.Error:
            continue
        if not rows:
            continue
        head = [h.strip().lower() for h in rows[0]]
        il = head.index("label") if "label" in head else 0
        ic = next((i for i, h in enumerate(head) if h.startswith("conc")), 1)
        out = {}
        for r in rows[1:]:
            try:
                out[r[il].strip()] = float(r[ic])
            except (IndexError, ValueError):
                continue
        unit = None
        m = UNIT_RE.search(head[ic].replace("_", "/").replace("per", "/")) if len(head) > ic else None
        if m:
            unit = UNIT_SHOW.get(m.group(1).lower())
        return out, unit, f["name"]
    return {}, None, None


def _sheet_unit(text):
    low = (text or "")
    m = re.search(r"standard[^.\n]{0,160}?" + UNIT_RE.pattern, low, re.I) or UNIT_RE.search(low)
    return UNIT_SHOW.get(m.group(m.lastindex).lower()) if m else None


def _role(name, explicit, std_labels, sheet_low):
    r = (explicit or "").strip().lower()
    if r in ("standard", "std", "calibrator", "standards"):
        return "standard"
    if r in ("blank", "empty", "background", "bkg", "ntc", "nrt", "buffer", "medium"):
        return "blank"
    if r in ("control", "vehicle", "positive", "negative", "pos", "neg", "qc", "ctrl", "positive control",
             "negative control"):
        return "control"
    if r in ("sample", "compound", "unknown", "treatment", "drug", "test"):
        return "sample"
    n = str(name or "").strip()
    if n in std_labels:
        return "standard"
    if re.match(r"^(std|standard|cal|calibrator)(?=[\W_\d]|$)", n, re.I):
        return "standard"
    if re.match(r"^s\d+$", n, re.I) and "standard" in sheet_low:
        return "standard"
    if re.match(r"^(blank|blk|bkg|background|buffer|empty|medium|media|ntc|nrt)\b", n, re.I):
        return "blank"
    if re.search(r"control|ctrl|^qc\b|^pos\b|^neg\b|vehicle|dmso|untreated", n, re.I):
        return "control"
    return "sample"


def _role_order(labels, sheet_text=""):
    low = (sheet_text or "").lower()
    rank = {"standard": 0, "sample": 1, "control": 2, "blank": 3}
    return sorted(labels, key=lambda x: (rank[_role(x, None, (), low)], _natural(x)))


def _read_map(p):
    """A plate map file as {well: (name, explicit role, conc)}: a long table (well, role, name, conc) or a grid
    (row letters down, column numbers across). Any plate size (two-letter rows for 1536 wells)."""
    from .tabular import rows as read_rows
    try:
        rs = read_rows(p, limit=4000)
    except Exception:  # noqa: BLE001 - not a table this reader knows
        return {}
    if not rs:
        return {}
    head = [h.strip().lower() for h in rs[0]]
    wells = {}
    if "well" in head:
        iw = head.index("well")
        iname = next((head.index(k) for k in ("name", "sample", "compound", "content", "label") if k in head), None)
        irole = head.index("role") if "role" in head else (head.index("type") if "type" in head else None)
        iconc = next((i for i, h in enumerate(head) if h.startswith("conc") or h in ("dose", "concentration")), None)
        for r in rs[1:]:
            if len(r) <= iw or not _well_rc(r[iw]):
                continue
            get = lambda i: (r[i].strip() if i is not None and len(r) > i else "")  # noqa: E731
            wells[r[iw].strip().upper()] = (get(iname), get(irole), get(iconc))
        return wells
    for i, r in enumerate(rs):
        nums = [c.strip() for c in r[1:]]
        if len(nums) >= 12 and all(n.isdigit() for n in nums[:12]):
            for rr in rs[i + 1:]:
                if not rr or not re.match(r"^[A-Za-z]{1,2}$", rr[0].strip()):
                    if wells:
                        break
                    continue
                for c, v in zip(nums, rr[1:]):
                    if v.strip() and c.isdigit():
                        wells[f"{rr[0].strip().upper()}{int(c)}"] = (v.strip(), "", "")
            return wells
    return {}


def _plate_size(wells):
    rc = [x for x in (_well_rc(w) for w in wells) if x]
    if not rc:
        return 0, 0, 0
    nr, nc = max(r for r, _ in rc) + 1, max(c for _, c in rc)
    for rows, cols in ((8, 12), (16, 24), (32, 48)):
        if nr <= rows and nc <= cols:
            return rows * cols, rows, cols
    return nr * nc, nr, nc


def _map_files(folder, det):
    files = (det or {}).get("files") or []
    maps = [f["name"] for f in files if f.get("kind") == "map"]
    if not maps:   # long maps (well, role, name) are "long" tables to detect.py
        maps = [f["name"] for f in files if f.get("kind") == "long" and re.search(r"map|layout", f["name"], re.I)]
    return sorted(maps, key=_natural)


def plate_by_role(folder, assay, det, sheet_text=""):
    """The plate map with each well's role (standard, sample, control, blank), standards shaded by level, and a
    legend; for qPCR and multiplex runs the plate comes from the results export (labelplate.py)."""
    folder = Path(folder)
    low = (sheet_text or "").lower()
    std, _, _ = _standards_table(folder, det)
    wells, source, n_plates = {}, None, 0
    if assay in ("elisa", "platereader"):
        maps = _map_files(folder, det)
        n_plates = len(maps)
        for name in maps:
            got = _read_map(folder / name)
            if got:
                wells = {w: {"name": v[0], "role": _role(v[0], v[1], std, low), "conc": v[2]} for w, v in got.items()
                         if v[0] or v[1]}
                source = name
                break
    elif assay in ("qpcr", "multiplex"):
        from .labelplate import plate_for
        pm = plate_for(folder, assay)
        if pm:
            source, n_plates = pm.get("source"), 1
            wells = {w: {"name": v.get("name") or "", "role": _role(v.get("name"), v.get("role"), std, low), "conc": ""}
                     for w, v in (pm.get("wells") or {}).items() if v.get("name") or v.get("role")}
    if not wells:
        return None
    size, nr, nc = _plate_size(wells)
    # standards shaded by level: the highest concentration darkest (by the standards table, else the label's number)
    levels = sorted({v["name"] for v in wells.values() if v["role"] == "standard"},
                    key=lambda n: (-(std.get(n) if n in std else _conc(wells, n) or 0), _natural(n)))
    for v in wells.values():
        if v["role"] == "standard" and len(levels) > 1:
            v["shade"] = round(levels.index(v["name"]) / (len(levels) - 1), 3)
    by = Counter(v["role"] for v in wells.values())
    legend = [{"role": r, "label": ROLE_LABEL[r] if len({v["name"] for v in wells.values() if v["role"] == r}) != 1
               or r in ("standard", "sample") else ROLE_LABEL[r][:-1], "wells": by[r]} for r in KEY_ROLES if by.get(r)]
    if size > len(wells):
        legend.append({"role": "empty", "label": "Empty", "wells": size - len(wells)})
    return {"rows": [_row_name(i) for i in range(nr)], "cols": list(range(1, nc + 1)), "size": size,
            "wells": {w: {k: v[k] for k in ("name", "role", "shade") if k in v} for w, v in wells.items()},
            "legend": legend, "source": source, "n_plates": max(n_plates, 1)}


def _conc(wells, name):
    for v in wells.values():
        if v["name"] == name:
            try:
                return float(v.get("conc") or "nan")
            except ValueError:
                return None
    return None


# ------------------------------------------------------------------ the facts, per assay family
def _reads_header(folder, det):
    """The words above a plate grid in the reads files ("Plate1 (SoftMax Pro), endpoint absorbance")."""
    out = []
    for f in (det or {}).get("files") or []:
        if f.get("assay") == "plate" and f.get("kind") in ("reads", "long"):
            from .tabular import rows as read_rows
            try:
                rs = read_rows(Path(folder) / f["name"], limit=12)
            except Exception:  # noqa: BLE001
                continue
            for r in rs:
                cells = [c for c in r if c]
                if cells and not any(c.isdigit() for c in cells[:3]) and not re.match(r"^[A-Pa-p]$", cells[0]):
                    out.append(" ".join(cells))
    return " ".join(out)


def _read_words(text):
    """The read: "OD450 − OD620" from "OD450 - OD620" or "450 nm with a 620 nm reference"; else the mode."""
    m = re.search(r"OD\s*(\d{3})\s*[-−–]\s*OD\s*(\d{3})", text, re.I)
    if m:
        return f"OD{m.group(1)} − OD{m.group(2)}"
    m = re.search(r"(\d{3})\s*nm\s+with\s+an?\s+(\d{3})\s*nm\s+reference", text, re.I)
    if m:
        return f"OD{m.group(1)} − OD{m.group(2)}"
    m = re.search(r"\bOD\s*(\d{3})\b", text, re.I) or re.search(r"absorbance (?:at|of) (\d{3})\s*nm", text, re.I)
    if m:
        return f"OD{m.group(1)}"
    for w in ("luminescence", "fluorescence", "absorbance"):
        if w in text.lower():
            return w.capitalize()
    return None


def _found(names, text):
    low = (text or "").lower()
    return next((n for n in names if re.search(r"(?<![\w-])" + re.escape(n.lower()) + r"(?![\w-])", low)), None)


def _dilution(text):
    low = (text or "").lower()
    m = re.search(r"dilut\w*\s+(?:\w+\s+){0,3}?(1\s*:\s*\d+)", low) or re.search(r"(1\s*:\s*\d+)\s+dilution", low)
    if m:
        return "diluted " + m.group(1).replace(" ", "")
    if re.search(r"\b(not|un)\s*diluted\b|\bundiluted\b|\bneat\b", low):
        return "not diluted"
    return None


def _labels_by_role(pl, role):
    return sorted({v["name"] for v in pl["wells"].values() if v["role"] == role and v["name"]}, key=_natural)


def _replicates(pl, role):
    c = Counter(v["name"] for v in pl["wells"].values() if v["role"] == role and v["name"])
    return replicate_word(list(c.values()))


def _plate_facts(assay, det, folder, text, pl):
    """ELISA and plate readers: plate and read, standards (levels and range), samples, controls."""
    facts = []
    header = _reads_header(folder, det)
    size = pl["size"] if pl else None
    if not size:
        m = next((re.search(r"(\d+)-well", f.get("why") or "") for f in det.get("files") or []
                  if re.search(r"(\d+)-well", f.get("why") or "")), None) or re.search(r"(\d+)-well", text or "")
        size = int(m.group(1)) if m else None
    read = _read_words(header) or _read_words(text or "")
    who = _found(READERS + KITS, header) or _found(READERS + KITS, text)
    n_plates = (pl or {}).get("n_plates") or 1
    value = f"{size:,} wells" if size else None
    if value and n_plates > 1:
        value = f"{n_plates} plates of {size:,} wells"
    facts.append(fact("plate", "Plate", value, ", ".join(x for x in (read, who) if x) or "read not stated"))
    std, unit, _ = _standards_table(folder, det)
    unit = unit or _sheet_unit(text)
    std_names = _labels_by_role(pl, "standard") if pl else sorted(std, key=_natural)
    concs = sorted({std[n] for n in std_names if n in std} | ({c for c in std.values()} if not pl else set()),
                   reverse=True)
    if std_names or std:
        n = len(std_names) or len(std)
        rep = _replicates(pl, "standard") if pl else None
        nz = [c for c in concs if c > 0]
        detail = (f"{num(nz[0])} → {num(nz[-1])}{' ' + unit if unit else ''}" + (", plus a zero" if 0 in concs else "")
                  if nz else "concentrations not stated")
        facts.append(fact("standards", "Standards", f"{n} levels" + (f", {rep}" if rep else ""), detail))
    elif assay == "elisa":
        facts.append(fact("standards", "Standards", None, "no standards on the plate map or in a table"))
    samples = _labels_by_role(pl, "sample") if pl else list((det or {}).get("samples") or [])
    if pl and assay == "platereader" and any(v.get("role") == "sample" for v in pl["wells"].values()):
        doses = _doses(folder, det)
        if doses:
            facts.append(fact("compounds", "Compounds", plural(doses["n"], "compound"), doses["detail"]))
    if samples:
        rep = _replicates(pl, "sample") if pl else None
        facts.append(fact("samples", "Samples", f"{len(samples):,}" + (f", {rep}" if rep else ""),
                          ", ".join(x for x in (compress(samples, limit=4), _dilution(text)) if x)))
    else:
        facts.append(fact("samples", "Samples", None, "no samples on a plate map"))
    ctrl = _labels_by_role(pl, "control") if pl else []
    blanks = _labels_by_role(pl, "blank") if pl else []
    if ctrl or blanks:
        bits = [plural(len(ctrl), "control")] if ctrl else []
        bits += [plural(len(blanks), "blank")] if blanks else []
        rep = _replicates(pl, "control") if ctrl else _replicates(pl, "blank")
        names = ", ".join(f"“{c}”" for c in (ctrl or blanks)[:3])
        facts.append(fact("controls", "Controls", " and ".join(bits), names + (f", {rep}" if rep else "")))
    else:
        facts.append(fact("controls", "Controls", None, "none on the plate map" if pl else None))
    return facts[:4]


def _doses(folder, det):
    """Compounds on a dose-response map: how many, doses each and the dose range (from the map's conc column)."""
    for name in _map_files(folder, det):
        got = _read_map(Path(folder) / name)
        by = {}
        for nm, role, conc in got.values():
            if (role or "").lower() in ("compound", "drug", "treatment") and conc:
                try:
                    by.setdefault(nm, set()).add(float(conc))
                except ValueError:
                    continue
        if by:
            ds = [len(v) for v in by.values()]
            allc = sorted(c for v in by.values() for c in v if c > 0)
            per = f"{statistics.median_low(ds)} doses each" if len(set(ds)) == 1 else f"{min(ds)}–{max(ds)} doses each"
            return {"n": len(by), "detail": per + (f", {num(allc[0])}–{num(allc[-1])}" if allc else "")}
    return None


def _qpcr_facts(det, folder, text, pl):
    facts = [fact("plate", "Plate", f"{pl['size']:,} wells" if pl else None,
                  _found(READERS, text) or (f"from {pl['source']}" if pl else None))]
    targets, samples = set(), set()
    try:
        from .assays import qpcr
        for f in (det or {}).get("files") or []:
            if f.get("assay") != "qpcr":
                continue
            try:
                df = qpcr.read_export(Path(folder) / f["name"])
            except Exception:  # noqa: BLE001 - not a results export this reader knows
                continue
            targets |= {str(t) for t in df.get("target", []) if str(t).strip() and str(t) != "nan"}
            task = df["task"].astype(str).str.lower() if "task" in df else None
            names = df["sample"].astype(str) if "sample" in df else []
            for i, s in enumerate(names):
                if s.strip() and s != "nan" and (task is None or task.iloc[i] in ("unknown", "", "nan")):
                    samples.add(s)
    except ImportError:
        pass
    ref = re.search(r"reference genes?\s*[:=]?\s*`?([A-Za-z0-9\-]+)", text or "", re.I)
    facts.append(fact("targets", "Targets", plural(len(targets), "gene") if targets else None,
                      (", ".join(sorted(targets, key=_natural)[:6]) + (f"; reference {ref.group(1)}" if ref else ""))
                      if targets else (f"reference {ref.group(1)}" if ref else None)))
    facts.append(fact("samples", "Samples", f"{len(samples):,}" if samples else None,
                      compress(sorted(samples, key=_natural), limit=4) if samples else None))
    stds = sum(1 for v in (pl or {}).get("wells", {}).values() if v["role"] == "standard")
    series = [f["name"] for f in (det or {}).get("files") or [] if re.search(r"std|standard", f["name"], re.I)]
    facts.append(fact("standards", "Standards", plural(stds, "well") if stds else
                      (plural(len(series), "dilution series", "dilution series") if series else None),
                      ", ".join(series[:2]) or None))
    return facts


def _multiplex_facts(det, folder, text, pl):
    an = list((det or {}).get("analytes") or [])
    samples = _labels_by_role(pl, "sample") if pl else list((det or {}).get("samples") or [])
    stds = _labels_by_role(pl, "standard") if pl else []
    fmt = {"xponent": "xPONENT", "bioplex": "Bio-Plex", "msd": "MSD", "legendplex": "LEGENDplex", "long": "long table"}
    return [fact("analytes", "Analytes", plural(len(an), "analyte") if an else None, compress(an, limit=5) if an else None),
            fact("samples", "Samples", f"{len(samples):,}" if samples else None,
                 compress(samples, limit=4) if samples else None),
            fact("standards", "Standards", f"{len(stds)} levels" if stds else None, compress(stds, limit=4) if stds else None),
            fact("plate", "Plate", f"{pl['size']:,} wells" if pl else None,
                 (fmt.get((det or {}).get("format"), (det or {}).get("format")) or "") + (" export" if det.get("format") else ""))]


def _flow_facts(det, folder, text):
    fcs = [f for f in (det or {}).get("files") or [] if f.get("assay") in ("flow",)]
    names = [f.get("sample") or Path(f["name"]).stem for f in fcs]
    detail = ", ".join(names) if len(names) <= 4 else f"{names[0]} … {names[-1]}"
    ev = [int(f.get("events") or 0) for f in fcs if f.get("events")]
    if ev:
        lo, hi = min(ev), max(ev)
        per = f"{lo:,} per file" if lo == hi else f"{lo:,}–{hi:,} per file"
        ev_fact = fact("events", "Events", per, f"{sum(ev):,} in all")
    else:
        ev_fact = fact("events", "Events", None)
    panel = (det or {}).get("panel") or {}
    stains = [FLUOR.sub("", s).strip() or s for s in panel.values()]
    facts = [fact("files", "Files", plural(len(fcs), "FCS file") if fcs else None, detail if fcs else None), ev_fact,
             fact("panel", "Panel", plural(len(panel), "stain") if panel else None,
                  ", ".join(stains) if panel else "no stain names in the FCS files")]
    groups = _groups(det, folder, text)
    cyt = next((f.get("cytometer") for f in fcs if f.get("cytometer")), None)
    if groups or not cyt:
        facts.append(groups or fact("groups", "Groups", None, "the sheet and file names name no groups"))
    else:
        facts.append(fact("cytometer", "Cytometer", cyt, "from the FCS files"))
    return facts


def _groups(det, folder, text):
    try:
        from .start_sheet import guess_groups
        g = guess_groups(det, folder, text or "")
    except Exception:  # noqa: BLE001 - a guess at groups is advice only
        g = None
    if not g or len(g.get("groups") or []) < 2 or g.get("source") == "the file names":
        return None
    gs = g["groups"]
    return fact("groups", "Groups", plural(len(gs), "group"),
                ", ".join(f"{x['name']} ({len(x['samples'])})" for x in gs[:4]) + f", from {g['source']}")


def _scrna_facts(det, folder, text):
    sc = next((f for f in (det or {}).get("files") or [] if f.get("assay") == "scrna"), None)
    cells = genes = None
    donors, conds, key, ccol = None, None, (det or {}).get("sample_key"), None
    if sc and sc["name"].lower().endswith(".h5ad"):
        try:
            import anndata
            a = anndata.read_h5ad(Path(folder) / sc["name"], backed="r")
            try:
                cells, genes = int(a.n_obs), int(a.n_vars)
                obs = a.obs
                key = key if key in obs.columns else None
                if key:
                    donors = int(obs[key].astype(str).nunique())
                ccol = next((c for c in obs.columns if c.lower() in CONDITION_COLS), None)
                if ccol:
                    vc = obs[ccol].astype(str)
                    if key:
                        per = obs.assign(_c=vc, _k=obs[key].astype(str)).groupby("_c", observed=True)["_k"].nunique()
                        conds = [(str(k), int(v), "donor" if key.lower().startswith("donor") else "sample")
                                 for k, v in per.sort_values(ascending=False).items()]
                    else:
                        conds = [(str(k), int(v), "cell") for k, v in vc.value_counts().items()]
            finally:
                a.file.close()
        except Exception:  # noqa: BLE001 - an unreadable matrix leaves the facts not stated
            pass
    elif sc:
        try:
            from .web_preview import cells_info
            info = cells_info(Path(folder) / sc["name"])
            cells, genes = info.get("cells"), info.get("genes")
        except Exception:  # noqa: BLE001
            pass
    cells = cells or (det or {}).get("cells")
    facts = [fact("cells", "Cells", f"{cells:,}" if cells else None, sc["name"] if sc else None),
             fact("genes", "Genes", f"{genes:,}" if genes else None, "in the count matrix" if genes else None),
             fact("donors", "Donors" if (key or "").lower().startswith("donor") else "Samples",
                  f"{donors:,}" if donors else None, f"the {key} column" if key else "no sample column found")]
    if conds and len(conds) <= 8:
        detail = ", ".join(f"{c} ({n:,} {w}{'s' if n != 1 else ''})" if i == 0 else f"{c} ({n:,})"
                           for i, (c, n, w) in enumerate(conds[:4]))
        facts.append(fact("conditions", "Conditions", plural(len(conds), "condition"), f"{detail}; the {ccol} column"))
    else:
        facts.append(fact("conditions", "Conditions", None, "no condition column found" if sc else None))
    return facts


def _omics_facts(assay, det, folder, text):
    from .tabular import rows as read_rows
    files = [f for f in (det or {}).get("files") or [] if f.get("assay") == assay]
    samples = list((det or {}).get("samples") or [])
    n_rows = None
    if files:
        p = Path(folder) / files[0]["name"]
        try:
            with open(p, "rb") as fh:
                n_rows = max(0, sum(1 for _ in fh) - 1) if p.stat().st_size < 200_000_000 else None
        except OSError:
            pass
        if not samples:
            try:
                head = read_rows(p, limit=1)[0]
                samples = head[1:]
            except Exception:  # noqa: BLE001
                pass
    fmts = sorted({str(f.get("format")) for f in files if f.get("format")})
    word = "Genes" if assay == "bulkrna" else "Proteins"
    return [fact("samples", "Samples", f"{len(samples):,}" if samples else None, compress(samples, limit=4) if samples else None),
            fact(word.lower(), word, f"{n_rows:,}" if n_rows else None, files[0]["name"] if files else None),
            _groups(det, folder, text) or fact("groups", "Conditions", None, "no condition column or sheet groups found"),
            fact("format", "Format", ", ".join(fmts) if fmts else None, plural(len(files), "file") if files else None)]


def _survival_facts(det, folder, text):
    groups = (det or {}).get("survival_groups") or {}
    animals = list((det or {}).get("samples") or [])
    files = [f for f in (det or {}).get("files") or [] if f.get("assay") == "survival"]
    kind = next((f.get("kind") for f in files), None)
    return [fact("animals", "Animals", f"{len(animals):,}" if animals else None, compress(animals, limit=4) if animals else None),
            fact("groups", "Groups", plural(len(groups), "group") if groups else None,
                 ", ".join(f"{g} ({len(v)})" for g, v in list(groups.items())[:4]) if groups else None),
            fact("data", "Measured", {"tumour": "Tumour sizes", "survival": "Survival times"}.get(kind, kind) if kind else None,
                 "per animal over days" if kind == "tumour" else ("time and event per animal" if kind else None)),
            fact("files", "Files", plural(len(files), "table") if files else None,
                 ", ".join(f["name"] for f in files[:2]) or None)]


def _lanes(text):
    low = (text or "").lower()
    m = re.search(r"\b(\d+|[a-z]+)\s+lanes\b(?:\s+are)?\s*(?:loaded)?", low)
    if m and _count_word(m.group(1)):
        return _count_word(m.group(1))
    hi = [int(b) for _, b in re.findall(r"\blanes?\s+(\d+)\s*[-–]\s*(\d+)", low)]
    hi += [int(a) for a in re.findall(r"\blanes?\s+(\d+)\b", low)]
    return max(hi) if hi else None


def _image_facts(assay, det, folder, text):
    imgs = [f for f in (det or {}).get("files") or [] if f.get("assay") == "image"]
    shapes = [f.get("shape") or (list(reversed(f["size"])) if f.get("size") else None) for f in imgs]
    shapes = [s for s in shapes if s]
    dims = None
    if shapes:
        s = shapes[0]
        hw = s[-3:-1] if len(s) >= 3 and s[-1] in (3, 4) else s[-2:]
        dims = f"{hw[1]:,} × {hw[0]:,} px"
    bits = next((f.get("dtype") for f in imgs if f.get("dtype")), None)
    bit_word = {"uint8": "8-bit", "uint16": "16-bit", "float32": "32-bit float", "float64": "64-bit float"}.get(bits, bits)
    low = (text or "").lower()
    n = len(imgs)
    if assay in ("westernblot", "gel"):
        lanes = _lanes(text)
        facts = [fact("images", "Scans" if assay == "westernblot" else "Images", plural(n, "image") if n else None,
                      ", ".join(x for x in (dims, bit_word) if x) or None),
                 fact("lanes", "Lanes", f"{lanes}" if lanes else None, "from the sheet" if lanes else "the sheet gives no lane count")]
        if assay == "westernblot":
            kda = re.findall(r"([A-Za-z][\w\-/]{1,20})[^.\n]{0,30}?~?\s*(\d+)\s*kda", text or "", re.I)
            lc = re.search(r"loading control\s*[:=]\s*([^.\n;]+)", text or "", re.I) or \
                re.search(r"([\w\-β]+(?:\s+[\w\-β]+)?)\s+(?:as|is)\s+(?:the\s+)?loading control", text or "", re.I)
            facts += [fact("targets", "Targets", ", ".join(dict.fromkeys(f"{t} ({k} kDa)" for t, k in kda)) if kda else None),
                      fact("loading", "Loading control", _strip_md(lc.group(1)).rstrip(" .") if lc else None)]
        else:
            lad = re.search(r"ladder\s*[:=]\s*([^.\n(;]+)", text or "", re.I) or \
                re.search(r"(?:the\s+)?([\w\-+ ]{3,40}?)\s+(?:dna\s+)?ladder", text or "", re.I)
            gel = re.search(r"(\d+(?:\.\d+)?\s*%)\s*(?:\w+\s+)?agarose", text or "", re.I)
            facts += [fact("ladder", "Ladder", _strip_md(lad.group(1)).strip() if lad else None),
                      fact("gel", "Gel", (gel.group(1).replace(" ", "") + " agarose") if gel else None)]
        return facts
    if assay == "calcium":
        mv = [f for f in imgs if f.get("timeseries")]
        frames = next((s[0] for f, s in zip(imgs, shapes) if f.get("timeseries") and len(s) >= 3), None)
        hz = re.search(r"(\d+(?:\.\d+)?)\s*hz\b", low)
        return [fact("movies", "Movies", plural(len(mv) or n, "movie") if (mv or n) else None, imgs[0]["name"] if imgs else None),
                fact("frames", "Frames", f"{frames:,}" if frames else None, "per movie" if frames else None),
                fact("rate", "Frame rate", f"{hz.group(1)} Hz" if hz else None, "from the sheet" if hz else None),
                fact("size", "Field", dims, bit_word)]
    if assay == "ihc3d":
        st = [f for f in imgs if f.get("zstack")]
        planes = next((s[0] for f, s in zip(imgs, shapes) if f.get("zstack") == "stack" and len(s) >= 3), None)
        vox = re.search(r"voxel size\s*[:=]?\s*([\d.]+\s*µm[^.\n]{0,40})", text or "", re.I)
        return [fact("stacks", "Stacks", plural(len(st) or n, "stack") if (st or n) else None,
                     compress([Path(f["name"]).stem.replace(".ome", "") for f in imgs], limit=4) if imgs else None),
                fact("planes", "Planes", f"{planes:,}" if planes else None, "z planes per stack" if planes else None),
                fact("size", "Field", dims, bit_word),
                fact("voxel", "Voxel size", _strip_md(vox.group(1)) if vox else None, "from the sheet" if vox else None)]
    chans = sorted({f.get("channels") for f in imgs if f.get("channels")})
    ch_files = sorted({re.match(r"^(channel\s*\d+|ch\d+|c\d+)", Path(f["name"]).stem, re.I).group(1)
                       for f in imgs if re.match(r"^(channel\s*\d+|ch\d+|c\d+)", Path(f["name"]).stem, re.I)})
    n_ch = len(ch_files) if len(ch_files) > 1 else (max(chans) if chans else None)
    kinds = Counter(f.get("kind") for f in imgs)
    facts = [fact("images", "Images", plural(n, "image") if n else None,
                  ", ".join(x for x in (dims, bit_word) if x) or None),
             fact("channels", "Channels", f"{n_ch}" if n_ch else None,
                  ("one file per channel" if len(ch_files) > 1 else "fluorescence" if kinds.get("fluorescence")
                   else "brightfield RGB" if kinds.get("brightfield") else None) if n_ch else None)]
    wells = re.search(r"\b(96|384)-well plate\b", low)
    facts.append(fact("plate", "Plate", f"{wells.group(1)}-well plate" if wells else None, "from the sheet" if wells else None)
                 if wells else (_groups(det, folder, text) or fact("groups", "Groups", None, "no groups in the sheet")))
    facts.append(fact("modality", "Imaging", {"if": "Fluorescence", "ihc": "Brightfield"}.get(assay),
                      _found(("confocal", "widefield", "two-photon", "IN Cell Analyzer", "Operetta", "slide scanner"), text)))
    return facts


def glance(assay, det, folder, sheet_text="", pl=None):
    """The key facts of one experiment at a glance, by assay family (at most four)."""
    det = det or {}
    try:
        if assay in ("elisa", "platereader"):
            return _plate_facts(assay, det, folder, sheet_text, pl)
        if assay == "qpcr":
            return _qpcr_facts(det, folder, sheet_text, pl)
        if assay == "multiplex":
            return _multiplex_facts(det, folder, sheet_text, pl)
        if assay == "flow":
            return _flow_facts(det, folder, sheet_text)
        if assay == "scrna":
            return _scrna_facts(det, folder, sheet_text)
        if assay in ("bulkrna", "proteomics"):
            return _omics_facts(assay, det, folder, sheet_text)
        if assay == "survival":
            return _survival_facts(det, folder, sheet_text)
        if assay in IMAGE_ASSAYS:
            return _image_facts(assay, det, folder, sheet_text)
    except Exception as e:  # noqa: BLE001 - the facts are a summary; a reader failing leaves them unstated
        return [fact("files", "Data files", None, f"could not read the files ({type(e).__name__})")]
    files = [f for f in det.get("files") or [] if f.get("assay") not in (None, "sheet")]
    return [fact("files", "Data files", plural(len(files), "file") if files else None,
                 ", ".join(f["name"] for f in files[:3]) or None),
            fact("samples", "Samples", f"{len(det.get('samples') or []):,}" if det.get("samples") else None,
                 compress(det.get("samples") or [], limit=4) if det.get("samples") else None)]


# ------------------------------------------------------------------ the files, by role
GROUPS = (("data", "Data"), ("map", "Plate map"), ("standards", "Standards"), ("sheet", "Experiment sheet"),
          ("notes", "Notes"), ("other", "Other files"))
ROLE_ICON = {"flow": "chart-scatter", "scrna": "blend", "qpcr": "dna", "plate": "grid-3x3", "image": "image",
             "multiplex": "grid-3x3", "survival": "chart-column", "bulkrna": "table", "proteomics": "table"}


def _file_role(name, sn, sheet_name):
    low = name.lower()
    if sheet_name and name == sheet_name:
        return "sheet", "Experiment sheet", "file-text"
    a, k = sn.get("assay"), sn.get("kind")
    if a == "plate" and k == "map" or (a == "plate" and k == "long" and re.search(r"map|layout", low)):
        return "map", "Plate map", "layout-grid"
    if a == "plate" and k == "standards":
        return "standards", "Standards", "spline"
    if a == "sheet":
        return "map", "Sample sheet", "table"
    if a == "plate":
        return "data", "Plate reads", "grid-3x3"
    if a == "image":
        word = ("Movie" if sn.get("timeseries") else "Z-stack" if sn.get("zstack") == "stack" else
                "Fluorescence image" if sn.get("kind") == "fluorescence" else "Image")
        return "data", word, "image"
    if a:
        word = {"flow": "FCS file", "scrna": "Count matrix", "qpcr": "qPCR export", "multiplex": "Multiplex export",
                "survival": "Animal table", "bulkrna": "Count table", "proteomics": "Protein table"}.get(a, "Data file")
        return "data", word, ROLE_ICON.get(a, "file")
    if re.match(r"^(source|licen[cs]e|readme|citation)", low):
        return "notes", "Source and licence" if low.startswith(("source", "licen")) else "Read me", "info"
    if Path(low).suffix in NOTE_SUFFIXES:
        return "notes", "Notes", "file-text"
    return "other", "File", "file"


def file_groups(folder, det, sheet_name=None, max_files=400):
    """The folder's own files (one level; the BenchAnalyst folder left out) grouped by role, each with its icon, size
    and the preview it gets (web_preview.preview_kind)."""
    from .web_preview import preview_kind
    folder = Path(folder)
    sniffed = {f["name"]: f for f in (det or {}).get("files") or []}
    groups = {g: [] for g, _ in GROUPS}
    try:
        entries = sorted(folder.iterdir(), key=lambda p: _natural(p.name))[:max_files]
    except OSError:
        entries = []
    for p in entries:
        if p.name.startswith(".") or p.name == "BenchAnalyst":
            continue
        if p.is_dir():
            groups["other"].append({"name": p.name, "dir": True, "bytes": None, "role": "Folder", "icon": "folder",
                                    "preview": "none"})
            continue
        sn = sniffed.get(p.name) or {}
        g, role, ic = _file_role(p.name, sn, sheet_name)
        try:
            size = p.stat().st_size
        except OSError:
            size = None
        groups[g].append({"name": p.name, "dir": False, "bytes": size, "role": role, "icon": ic,
                          "preview": preview_kind(p, sn)})
    return [{"group": g, "label": label, "files": groups[g]} for g, label in GROUPS if groups[g]]


# ------------------------------------------------------------------ the whole overview
def _signature(folder, sheet):
    f = Path(folder)
    try:
        items = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(f.iterdir())
                      if not p.name.startswith(".") and p.name != "BenchAnalyst")
    except OSError:
        items = ()
    return (str(f.resolve()), items, sheet)


def detection(folder):
    """detect.detect_folder, cached until a file in the folder changes."""
    from .detect import detect_folder
    sig = ("det",) + _signature(folder, None)
    if sig not in _CACHE:
        if len(_CACHE) > 64:
            _CACHE.clear()
        _CACHE[sig] = detect_folder(folder)
    return _CACHE[sig]


def overview(folder, assay=None, sheet_name=None, detected=None):
    """Everything the experiment page's overview shows, deterministically from the folder and its sheet. assay: the
    assay to read the files as (the scientist's choice), else the detected one."""
    from .detect import ASSAY_LABEL
    folder = Path(folder)
    sp = _sheet_path(folder, sheet_name)
    sig = ("ov", assay) + _signature(folder, sp.name if sp else None)
    if sig in _CACHE:
        return _CACHE[sig]
    text = _read_text(sp) if sp else ""
    det = detection(folder)
    det_assay = (detected or {}).get("assay") or det.get("assay")
    a = assay or det_assay
    head = sheet_title(text, folder.name)
    pl = plate_by_role(folder, a, det, text) if a in PLATE_ASSAYS else None
    out = {"title": head["title"], "title_source": head["source"], "date": head["date"], "folder": folder.name,
           "question": sheet_question(text), "assay": a, "assay_name": ASSAY_NAME.get(a, ASSAY_LABEL.get(a, a)),
           "detected": det_assay, "confidence": det.get("confidence"),
           "why": why_words(det, det_assay, text), "facts": glance(a, det, folder, text, pl) if a else
           glance(None, det, folder, text), "plate": pl,
           "files": file_groups(folder, det, sp.name if sp else None),
           "sheet": sp.name if sp else None, "sheet_modified": sp.stat().st_mtime if sp else None,
           "sheet_html": render_sheet(text) if text.strip() else "",
           "supported": [k for k in ASSAY_NAME if k in ASSAY_LABEL] + [k for k in ASSAY_LABEL if k not in ASSAY_NAME]
           + ["other"]}
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[sig] = out
    return out
