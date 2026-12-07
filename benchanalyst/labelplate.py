"""The plate map behind the Labels stage's plate view: which sample sits in which well, for every plate assay (ELISA
and plate readers from their layout file, qPCR from its results export, multiplex immunoassays from their export).

    plate_for(data_dir, assay=None) -> {rows, cols, wells: {A1: {name, role}}, source} or None
    wells_of(plate) -> {well: sample name}           what labeling.apply_ops needs to turn painted wells into samples

The plate is read again only when the folder's files change (a preview of every board move reads the sheet). Roles are
sample, standard, blank, ntc or control; only sample wells can be painted (labeling.py checks it against the sheet).
"""

import re
from pathlib import Path

ROWS = "ABCDEFGHIJKLMNOP"
WELL = re.compile(r"^([A-P])(\d{1,2})$")
TABLES = (".csv", ".txt", ".tsv", ".xlsx")
MAX_BYTES = 30_000_000
_CACHE: dict = {}


def plate_for(data_dir, assay=None):
    """The plate map of a plate assay's folder, or None. assay None (a run that has not computed yet, such as one at
    the Labeling checkpoint): every reader is tried, the cheap layout file first."""
    if not data_dir:
        return None
    d = Path(data_dir)
    if not d.is_dir():
        return None
    if assay not in (None, "elisa", "platereader", "plate", "qpcr", "multiplex"):
        return None
    try:
        files = sorted((p for p in d.iterdir() if p.is_file() and not p.name.startswith(".")), key=lambda p: p.name)
        sig = (str(d.resolve()), assay, tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in files))
    except OSError:
        return None
    if sig in _CACHE:
        return _CACHE[sig]
    pm = _read(d, assay, files)
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[sig] = pm
    return pm


def _read(d, assay, files):
    from .stages import plate_map
    if assay in (None, "elisa", "platereader", "plate"):
        pm = plate_map(d)
        if pm:
            return pm
    tables = [p for p in files if p.suffix.lower() in TABLES and p.stat().st_size < MAX_BYTES]
    if not tables:
        return None
    if assay in (None, "qpcr"):
        pm = _qpcr(tables)
        if pm:
            return pm
    if assay in (None, "multiplex"):
        pm = _multiplex(tables)
        if pm:
            return pm
    return None


def _grid(wells, source):
    """{rows, cols, wells, source}: a 96-well plate unless a well needs 384."""
    if not wells:
        return None
    nr = max(ROWS.index(w[0]) for w in wells) + 1
    nc = max(int(w[1:]) for w in wells)
    nr, nc = (16, 24) if nr > 8 or nc > 12 else (8, 12)
    return {"rows": list(ROWS[:nr]), "cols": list(range(1, nc + 1)), "wells": wells, "source": source}


def _well(v):
    m = WELL.match(str(v or "").strip().upper())
    return f"{m.group(1)}{int(m.group(2))}" if m else None


def _qpcr(tables):
    from .assays import qpcr
    for p in tables:
        try:
            df = qpcr.read_export(p)
        except Exception:  # noqa: BLE001 - not a qPCR results export
            continue
        wells = {}
        for _, r in df.iterrows():
            w = _well(r.get("well"))
            name = str(r.get("sample") or "").strip()
            if not w or w in wells:
                continue
            task = str(r.get("task") or "").strip().lower()
            role = {"standard": "standard", "ntc": "ntc", "nrt": "blank"}.get(task, "sample" if name else "")
            wells[w] = {"name": name, "role": role}
        pm = _grid(wells, p.name)
        if pm:
            return pm
    return None


def _multiplex(tables):
    from .assays import multiplex as mx
    for p in tables:
        try:
            plates = mx.read_any(p)
        except Exception:  # noqa: BLE001 - not a multiplex export
            continue
        wells = {}
        for pl in plates[:1]:
            for w, s, k in zip(pl.df["well"], pl.df["sample"], pl.df["kind"]):
                w = _well(w)
                if not w or w in wells:
                    continue
                name = str(s or "").strip()
                kind = str(k or "").strip().lower() or mx.classify(name)
                wells[w] = {"name": name, "role": {"blank": "blank", "standard": "standard",
                                                   "control": "control"}.get(kind, "sample")}
        pm = _grid(wells, p.name)
        if pm:
            return pm
    return None


def wells_of(plate):
    """{well: sample name} of a plate map (wells with a name only)."""
    return {w: v.get("name") for w, v in ((plate or {}).get("wells") or {}).items() if v.get("name")}
