"""Column choice for every *_write_table tool: pick, rename and lightly reshape a stored table's columns so the output
file has the columns an experiment sheet asks for, without a custom step.

`columns` (the tools' argument) is a list; each entry is
  - "field"                       the stored field under its own name (case-insensitive; aliases allowed);
  - {"out_name": "field"}         the stored field under the sheet's name (several pairs per dict are fine);
  - a field with a transform:     "field|first", {"well": "wells|first"}:
        |first     the first item of a list written as "A3;A4" or "A3, A4" (replicate wells, lanes)
        |last      the last item of such a list
        |count     how many items the list has
        |upper / |lower   the text in upper / lower case
        |round:N   the number rounded to N decimals
        |const:X   the constant X in every row (e.g. {"strain": "const:FNN23"} when one table is one group)
Transforms only reshape values that are already stored; they never compute a new number from several values.

    df = select_columns(df, fields, columns, aliases={"gene": "feature"}, what="de")
"""

import re

import pandas as pd

TRANSFORMS = ("first", "last", "count", "upper", "lower", "round", "const")
_SPLIT = re.compile(r"\s*[;,]\s*")


class ColumnError(ValueError):
    """A column spec that names no stored field, or an unknown transform. Tools re-raise it as their ToolError."""


def _parse(f):
    if f.startswith("const:"):
        return None, ("const", f[6:])
    if "|" in f:
        name, tr = f.split("|", 1)
        op, _, arg = tr.partition(":")
        if op not in TRANSFORMS:
            raise ColumnError(f"unknown transform '|{tr}' on '{name}'; transforms: |first, |last, |count, |upper, "
                              "|lower, |round:N, const:X")
        return name.strip(), (op, arg)
    return f.strip(), None


def _apply(s, tr, n):
    if tr is None:
        return s
    op, arg = tr
    if op == "const":
        return pd.Series([arg] * n)
    if op in ("first", "last", "count"):
        def one(v):
            if v is None or (isinstance(v, float) and pd.isna(v)):
                return v
            parts = [p for p in _SPLIT.split(str(v)) if p != ""] if isinstance(v, str) else list(v) \
                if isinstance(v, (list, tuple)) else [v]
            if op == "count":
                return len(parts)
            return (parts[0] if op == "first" else parts[-1]) if parts else None
        return s.map(one)
    if op in ("upper", "lower"):
        return s.map(lambda v: v if not isinstance(v, str) else (v.upper() if op == "upper" else v.lower()))
    if op == "round":
        try:
            k = int(arg or 0)
        except ValueError:
            raise ColumnError(f"|round needs a whole number of decimals, got '{arg}'") from None
        return pd.to_numeric(s, errors="coerce").round(k)
    return s


def select_columns(df, fields, columns=None, aliases=None, what=None):
    """The output table: `fields` (the table's default columns, in order) when columns is empty, else the spec.
    Field names match case-insensitively and through aliases ({"sheet_name": "field"}); an unknown name raises
    ColumnError listing the fields and the rename syntax."""
    df = df.reset_index(drop=True)
    if not columns:
        return df[[f for f in fields if f in df.columns]]
    lower = {str(c).lower(): c for c in df.columns}
    al = {str(k).lower(): v for k, v in (aliases or {}).items()}
    spec = []
    for c in columns:
        if isinstance(c, dict):
            spec += [(str(k), str(v)) for k, v in c.items()]
        else:
            spec.append((str(c).split("|", 1)[0].strip(), str(c)))
    out, bad = {}, []
    for o, f in spec:
        name, tr = _parse(f)
        if name is None:
            out[o] = _apply(None, tr, len(df))
            continue
        col = name if name in df.columns else lower.get(name.lower())
        if col is None:
            a = al.get(name.lower())
            col = a if a in df.columns else lower.get(str(a).lower()) if a else None
        if col is None:
            bad.append(name)
            continue
        out[o] = _apply(df[col], tr, len(df)).values
    if bad:
        raise ColumnError(f"unknown fields {bad}" + (f" for {what}" if what else "") + f"; fields: {list(df.columns)}. "
                          'Rename with {"sheet_name": "field"}; reshape with "field|first" (first of "A3;A4"), '
                          '|last, |count, |round:N, or {"col": "const:X"}')
    return pd.DataFrame(out)
