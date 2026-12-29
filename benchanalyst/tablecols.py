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
        |neg       the number with its sign changed
        |add:X     the number plus the constant X (X may be negative)
        |mul:X     the number times the constant X;  |div:X  divided by X
        |map:a=b;c=d   relabel values: a becomes b, c becomes d, any other value is kept (exact match first, then
                   ignoring case). Write a literal ; = | or \\ inside a label as \\; \\= \\| \\\\
Transforms chain left to right: {"norm_value": "dct|neg|add:-5"} writes -5 - dCt, "conc|div:1000|round:3" ng from pg,
{"arm": "group|map:ctrl=Control;tx=Treated"} the sheet's labels, "surv_t36|mul:100" a fraction as percent.
Transforms reshape or rescale one stored value with constants from the call (recorded with the writer's call); they
never combine several stored values, so every written number still derives from one stored artifact.

    df = select_columns(df, fields, columns, aliases={"gene": "feature"}, what="de")
"""

import re

import pandas as pd

TRANSFORMS = ("first", "last", "count", "upper", "lower", "round", "const", "neg", "add", "mul", "div", "map")
ARITH = ("neg", "add", "mul", "div")
_SPLIT = re.compile(r"\s*[;,]\s*")
SYNTAX = ("|first, |last, |count, |upper, |lower, |round:N, |neg, |add:X, |mul:X, |div:X, |map:a=b;c=d (chainable), "
          "const:X")


class ColumnError(ValueError):
    """A column spec that names no stored field, or an unknown transform. Tools re-raise it as their ToolError."""


def _split_esc(s, sep):
    """s split on `sep` where it is not escaped with a backslash; escapes are kept (removed by _unesc)."""
    parts, cur, i = [], "", 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            cur += s[i:i + 2]
            i += 2
            continue
        if ch == sep:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    parts.append(cur)
    return parts


def _unesc(s):
    return re.sub(r"\\(.)", r"\1", s)


def _parse_map(arg, name):
    """{"from": "to"} from "a=b;c=d" (\\; \\= \\| \\\\ escape a literal ; = | \\)."""
    m = {}
    for pair in _split_esc(arg, ";"):
        if not pair.strip():
            continue
        kv = _split_esc(pair, "=")
        if len(kv) != 2:
            raise ColumnError(f"|map on '{name}' needs from=to pairs separated by ';' (e.g. |map:ctrl=Control;tx=Treated), "
                              f"got '{_unesc(pair)}'; write a literal ; = | inside a label as \\; \\= \\|")
        m[_unesc(kv[0]).strip()] = _unesc(kv[1]).strip()
    if not m:
        raise ColumnError(f"|map on '{name}' has no from=to pairs (e.g. |map:ctrl=Control;tx=Treated)")
    return m


def _parse(f):
    """(field, [(op, arg), ...]) for "field|op:arg|op2"; (None, [("const", X)]) for "const:X"."""
    if f.startswith("const:"):
        return None, [("const", f[6:])]
    if "|" not in f:
        return f.strip(), []
    name, *trs = _split_esc(f, "|")
    out = []
    for tr in trs:
        op, _, arg = tr.strip().partition(":")
        if op == "map":
            out.append((op, _parse_map(arg, name.strip())))
            continue
        arg = _unesc(arg)
        if op not in TRANSFORMS or op == "const":
            raise ColumnError(f"unknown transform '|{tr}' on '{name}'; transforms: {SYNTAX}")
        if op in ("add", "mul", "div"):
            try:
                x = float(arg)
            except ValueError:
                raise ColumnError(f"|{op} needs a number, e.g. |{op}:-5, got '{arg}'") from None
            if op == "div" and x == 0:
                raise ColumnError("|div:0 divides by zero")
        out.append((op, arg))
    return name.strip(), out


def _apply_one(s, tr, n):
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
    if op == "map":
        low = {}
        for k, v in arg.items():
            low.setdefault(k.casefold(), v)

        def relabel(v):
            if v is None or (isinstance(v, float) and pd.isna(v)):
                return v
            keys = [str(v).strip()]
            if isinstance(v, float) and v.is_integer():
                keys.append(str(int(v)))
            for k in keys:
                if k in arg:
                    return arg[k]
            for k in keys:
                if k.casefold() in low:
                    return low[k.casefold()]
            return v
        return s.map(relabel)
    if op in ARITH:
        x = pd.to_numeric(s, errors="coerce")
        if op == "neg":
            return -x
        c = float(arg)
        return x + c if op == "add" else x * c if op == "mul" else x / c
    return s


def _apply(s, trs, n):
    for tr in trs:
        s = _apply_one(s, tr, n)
    return s


def select_columns(df, fields, columns=None, aliases=None, what=None):
    """The output table: `fields` (the table's default columns, in order) when columns is empty, else the spec.
    Field names match case-insensitively and through aliases ({"sheet_name": "field" or [candidates]}); an unknown name raises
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
        if col is None:              # an alias names one field or a list of candidates (the first the table has)
            a = al.get(name.lower())
            for x in (a if isinstance(a, (list, tuple)) else [a] if a else []):
                col = x if x in df.columns else lower.get(str(x).lower())
                if col is not None:
                    break
        if col is None:
            bad.append(name)
            continue
        out[o] = _apply(df[col], tr, len(df)).values
    if bad:
        raise ColumnError(f"unknown fields {bad}" + (f" for {what}" if what else "") + f"; fields: {list(df.columns)}. "
                          'Rename with {"sheet_name": "field"}; reshape with "field|first" (first of "A3;A4"), '
                          '|last, |count, |round:N, rescale with |neg, |add:X, |mul:X, |div:X (chainable: '
                          '"dct|neg|add:10"), relabel with |map:a=b;c=d, or {"col": "const:X"}')
    return pd.DataFrame(out)
