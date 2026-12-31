"""Technical replicates in bulk RNA-seq and proteomics: runs, lanes, libraries or injections of one biological sample.

A technical repeat measures the same material again: it is not a biological replicate, and counting it as one inflates
n (pseudoreplication). `bulk_load` / `prot_load` take `replicate_of=`: a sample-sheet column naming the biological
sample of each run (or a {run: sample} mapping). The runs of one sample are combined before anything else:

- bulk RNA-seq counts are summed per biological sample (DESeq2 collapseReplicates, edgeR sumTechReps);
- proteomics intensities are averaged on the log2 scale (the mean of the observed log2 values of the runs).

The collapsed sample keeps the sheet's fields its runs agree on; fields that differ between runs of one sample (lane,
file, injection order) are run-level and left out.

When no replicate_of is given, `technical_hint(samples, sheet, key)` looks for signs of technical repeats: run names
that differ only by a technical suffix (S1_inj1 / S1_inj2, _L001 / _L002, _tech1, _run2) or a sheet column that names a
biological unit (culture, donor, mouse, biological_sample ...) and groups runs that share every other field. The
finding says so and asks for the column; runs are never grouped by their order.

    replicate_map(samples, sheet, replicate_of) -> {run: biological sample}
    collapse_sheet(sheet, mapping) -> (sheet indexed by biological sample, [run-level columns left out])
    technical_hint(samples, sheet, key_column=None) -> None | {"by": "names"|"sheet", "groups": {...}, "column": ...}
"""

import re

import pandas as pd

# a technical suffix at the end of a run name: injection, technical replicate, run, lane, re-run, repeat
TECH_SUFFIX = re.compile(r"(?i)[_\-. ]+(?:tech(?:nical)?[_\-]?(?:rep(?:licate)?)?[_\-]?\d+|tr\d+|inj(?:ection)?[_\-]?\d+|"
                         r"run[_\-]?\d+|re[_\-]?run\d*|repeat\d*|lane[_\-]?\d+|L00\d)$")
# sheet columns that can name a biological unit (the run key column itself is never one)
BIO_COLUMN = re.compile(r"(?i)^(bio(?:logical)?[_ \-]?(?:sample|rep(?:licate)?|unit)?|biosample|culture|specimen|"
                        r"source(?:[_ \-]?sample)?|subject|donor|patient|individual|animal|mouse|mice|rat|organoid|"
                        r"clone|sample(?:[_ \-]?(?:id|name))?|replicate[_ \-]?of|parent(?:[_ \-]?sample)?)$")
# sheet columns that describe a run, not a sample (they may differ between runs of one sample)
RUN_COLUMN = re.compile(r"(?i)(run|lane|file|fastq|bam|raw|library|flow[_ ]?cell|injection|inj\b|order|date|time|"
                        r"position|well|plate[_ ]?pos|tech|path|md5|read)")


class ReplicateError(ValueError):
    pass


def replicate_map(samples, sheet, replicate_of):
    """{run: biological sample} from a sheet column name or a {run: sample} dict. Every run must have one."""
    samples = [str(s) for s in samples]
    if isinstance(replicate_of, dict):
        m = {str(k): str(v).strip() for k, v in replicate_of.items() if str(v).strip()}
        unknown = sorted(set(m) - set(samples))
        if unknown:
            raise ReplicateError(f"replicate_of names runs that are not in the table: {unknown[:8]}; runs are "
                                 f"{samples[:12]}")
        missing = [s for s in samples if s not in m]
        if missing:
            raise ReplicateError(f"replicate_of gives no biological sample for {missing[:8]}; give every run one "
                                 "(a run that is its own sample maps to its own name)")
        return {s: m[s] for s in samples}
    col = str(replicate_of)
    if sheet is None or not len(sheet):
        raise ReplicateError("replicate_of names a sample-sheet column, but no sample sheet was read; give "
                             "sample_sheet, or replicate_of as {run: biological sample}")
    hit = next((c for c in sheet.columns if str(c) == col), None) or \
        next((c for c in sheet.columns if str(c).strip().lower() == col.strip().lower()), None)
    if hit is None:
        raise ReplicateError(f"no column {col!r} in the sample sheet; columns: {list(sheet.columns)}")
    out, missing = {}, []
    for s in samples:
        v = sheet.at[s, hit] if s in sheet.index else None
        if isinstance(v, pd.Series):
            v = v.iloc[0]
        if v is None or (isinstance(v, float) and pd.isna(v)) or not str(v).strip():
            missing.append(s)
        else:
            out[s] = str(v).strip()
    if missing:
        raise ReplicateError(f"the sheet's {hit!r} column has no value for {missing[:8]}; every run needs its "
                             "biological sample")
    return out


def groups_of(mapping):
    """{biological sample: [runs]} in the table's order."""
    out = {}
    for run, bio in mapping.items():
        out.setdefault(bio, []).append(run)
    return out


def collapse_sheet(sheet, mapping, replicate_column=None):
    """The sheet indexed by biological sample: a field is kept when the runs of every sample agree on it; fields that
    differ between runs of one sample (run-level: lane, file) are left out and named. Returns (sheet, left_out)."""
    if sheet is None or not len(sheet):
        return sheet, []
    grp = groups_of(mapping)
    rows, left_out = {}, []
    cols = [c for c in sheet.columns if c != replicate_column]
    for c in cols:
        vals = {}
        ok = True
        for bio, runs in grp.items():
            v = {str(sheet.at[r, c]) for r in runs if r in sheet.index and isinstance(sheet.at[r, c], str)
                 and str(sheet.at[r, c]).strip()}
            if len(v) > 1:
                ok = False
                break
            vals[bio] = next(iter(v)) if v else None
        if not ok:
            left_out.append(str(c))
            continue
        for bio, v in vals.items():
            if v is not None:
                rows.setdefault(bio, {})[c] = v
    out = pd.DataFrame.from_dict(rows, orient="index") if rows else pd.DataFrame(index=list(grp))
    out = out.reindex([b for b in grp])
    # sheet rows for samples that are not runs of the table stay (they name nothing here, as before)
    extra = sheet.loc[[i for i in sheet.index if i not in mapping and i not in grp],
                      [c for c in out.columns if c in sheet.columns]]
    if len(extra):
        out = pd.concat([out, extra])
    out.index = out.index.astype(str)
    out.index.name = sheet.index.name
    return out, left_out


def strip_technical(name):
    """The run name without a technical suffix ('S1_inj2' -> 'S1'), or None when it has none."""
    m = TECH_SUFFIX.search(str(name))
    if not m or m.start() == 0:
        return None
    return str(name)[:m.start()].rstrip("_-. ") or None


def technical_hint(samples, sheet=None, key_column=None):
    """Signs that some runs are technical repeats of one sample, or None. Run names: >= 2 runs share a stem after a
    technical suffix is removed. Sheet: a column named like a biological unit whose values group >= 2 runs that agree
    on every other sample-level field, and that is finer than the other fields (not the condition itself)."""
    samples = [str(s) for s in samples]
    stems = {}
    for s in samples:
        st = strip_technical(s)
        if st:
            stems.setdefault(st, []).append(s)
    rep = {k: v for k, v in stems.items() if len(v) >= 2}
    if rep:
        return {"by": "names", "groups": rep}
    if sheet is None or not len(sheet):
        return None
    sh = sheet.loc[[s for s in samples if s in sheet.index]]
    if len(sh) < 3:
        return None
    sample_cols = [c for c in sh.columns if not RUN_COLUMN.search(str(c))]
    for c in sh.columns:
        if str(c) == str(key_column) or not BIO_COLUMN.match(str(c).strip()):
            continue
        v = sh[c].astype(str).str.strip()
        if (v == "").any() or v.isin(["nan", "None"]).any():
            continue
        grp = {k: list(g.index) for k, g in sh.groupby(v, sort=False)}
        if len(grp) < 2 or max(len(g) for g in grp.values()) < 2 or len(grp) == len(sh):
            continue
        others = [o for o in sample_cols if o != c]
        consistent = all(sh.loc[g, o].astype(str).nunique() == 1 for g in grp.values() for o in others)
        finer = all(sh[o].astype(str).nunique() < len(grp) for o in others) if others else True
        if consistent and finer:
            return {"by": "sheet", "column": str(c), "groups": {k: g for k, g in grp.items() if len(g) >= 2}}
    return None


def hint_message(hint, tool):
    """The finding text for a technical-replicate hint (tool: 'bulk_load' or 'prot_load')."""
    ex = "; ".join(f"{k}: {', '.join(v[:4])}{' ...' if len(v) > 4 else ''}" for k, v in list(hint["groups"].items())[:4])
    if hint["by"] == "names":
        where = f"Run names differ only by a technical suffix (run, injection, lane, technical replicate): {ex}."
        fix = (f"If these are repeated runs of one sample, give {tool} replicate_of with a sheet column (or "
               "{run: sample}) naming each run's biological sample")
    else:
        where = (f"The sheet's {hint['column']!r} column groups runs that share every other field: {ex}.")
        fix = f"If these runs are technical repeats, load again with replicate_of='{hint['column']}'"
    combine = "summed" if tool == "bulk_load" else "averaged on the log2 scale"
    return (f"{where} Technical repeats are not biological replicates: tested as separate samples they inflate n. "
            f"{fix}; they are then {combine} per biological sample. Do not group runs by their order or guess "
            "which runs belong together; if nobody can say, report every run as a sample and state that n may "
            "count technical repeats.")
