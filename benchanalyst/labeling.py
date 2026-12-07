"""The Labeling sheet (redesign 3C): an analysis's samples by condition fields, edited in bulk, and corrections said in
words that the assistant turns into proposed cell changes.

The sheet is a view of the Labeling labels ({sample: {group, replicate, control, units, pair, fields}}, as the agent's
propose_labels and record_conditions leave them and as versions keep them): every condition field is a column, one of
them is the field the groups are compared by (the labels' group), and the control role, replicate type, pair and units
are columns too. Nothing here writes files or calls a model: web_setup.py saves an applied sheet as a new version of
the analysis (versions.py) and asks the model for proposals; this module checks every change against the sheet.

    from_labels(labels, meta=None) -> sheet          meta: what a saved sheet remembers (field order, group field,
                                                     the cells still suggested by the model, the groups declared on
                                                     the board in their order)
    to_labels(sheet) -> labels                       what a version stores and a re-run records as the conditions
    apply_ops(sheet, ops, wells=None) -> (sheet, changes, field_ops)
                                                     wells: {well: sample} of the plate map, for painted wells
    board_order(sheet, field) -> [value]             the board's columns of a field: declared groups, then the rest
    validate_changes(sheet, changes) -> changes      [{sample, field, old, new}] against the sheet, or SheetError
    propose_rules(sheet, text) -> proposal           the deterministic reading of simple corrections (no model)
    parse_model_reply(sheet, text) -> proposal       the model's JSON reply, checked
"""

import copy
import json
import re

from .stats import CONTROL_ROLES

ROLE_FIELDS = ("control", "replicate", "pair", "units")
ROLE_LABELS = {"control": "Control role", "replicate": "Replicate", "pair": "Pair", "units": "Units"}
REPLICATES = ("biological", "technical")
RESERVED = {"sample"}
MAX_VALUE = 80
FIELD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-/+]{0,39}$")


class SheetError(ValueError):
    """A change the sheet refuses (an unknown sample or field, a value a column does not take)."""


class ReplyFormatError(SheetError):
    """The model's reply is not the JSON asked for (as opposed to a proposal the sheet refuses)."""


# ------------------------------------------------------------------ labels <-> sheet
def from_labels(labels, meta=None):
    meta = meta or {}
    samples = list(labels or {})
    cond, rows = [], {}
    for s in samples:
        lb = labels[s] or {}
        f = {str(k): "" if v is None else str(v) for k, v in (lb.get("fields") or {}).items()}
        pair = str(lb.get("pair") or "") or f.get("subject", "")
        for k in f:
            if k not in cond and k not in ROLE_FIELDS and k not in RESERVED and k != "subject":
                cond.append(k)
        rows[s] = {**{k: v for k, v in f.items() if k not in ROLE_FIELDS and k != "subject"},
                   "control": _role("control", lb.get("control") or "none"),
                   "replicate": _role("replicate", lb.get("replicate") or "biological"),
                   "pair": pair, "units": str(lb.get("units") or ""), "_group": str(lb.get("group") or "")}
    group_field = meta.get("group_field")
    if group_field not in cond:
        group_field = None
    labelled = [s for s in samples if rows[s]["_group"]]
    if group_field is None and labelled:
        group_field = next((f for f in cond if all(rows[s].get(f, "") == rows[s]["_group"] for s in labelled)), None)
        if group_field is None:
            group_field = "group"
            if "group" not in cond:
                cond.insert(0, "group")
            for s in samples:
                rows[s]["group"] = rows[s]["_group"]
    for s in samples:
        rows[s].pop("_group", None)
        for f in cond:
            rows[s].setdefault(f, "")
    # the sheet's own columns stay, in its order, even while empty (a column just added has no values yet)
    order = [f for f in meta.get("fields") or [] if f in cond or (f not in ROLE_FIELDS and f not in RESERVED
                                                                  and f != "subject")]
    cond = order + [f for f in cond if f not in order]
    for s in samples:
        for f in order:
            rows[s].setdefault(f, "")
    suggested = {s: [f for f in fs if f in cond or f in ROLE_FIELDS]
                 for s, fs in (meta.get("suggested") or {}).items() if s in rows}
    levels = {f: [str(v) for v in vs if str(v)] for f, vs in (meta.get("levels") or {}).items()
              if f in cond and isinstance(vs, list)}
    return {"samples": samples, "fields": cond, "group_field": group_field, "rows": rows,
            "suggested": {s: fs for s, fs in suggested.items() if fs}, "levels": {f: v for f, v in levels.items() if v}}


def to_labels(sheet):
    gf = sheet.get("group_field")
    out = {}
    for s in sheet["samples"]:
        r = sheet["rows"][s]
        fields = {f: r.get(f, "") for f in sheet["fields"] if r.get(f, "") != "" and f != "group"}
        out[s] = {"group": r.get(gf, "") if gf else "", "replicate": r.get("replicate") or "biological",
                  "control": r.get("control") or "none", "units": r.get("units", ""), "pair": r.get("pair", ""),
                  **({"fields": fields} if fields else {})}
    return out


def suggested_all(sheet):
    """Every filled condition cell, marked as suggested (labels the agent wrote that nobody has accepted yet)."""
    return {s: [f for f in sheet["fields"] if sheet["rows"][s].get(f, "") != ""] for s in sheet["samples"]
            if any(sheet["rows"][s].get(f, "") != "" for f in sheet["fields"])}


def groups(sheet):
    """{value: n} of the compared field over the samples a test would use (no controls, no technical replicates)."""
    gf = sheet.get("group_field")
    out = {}
    if not gf:
        return out
    for s in sheet["samples"]:
        r = sheet["rows"][s]
        if r.get("control", "none") != "none" or r.get("replicate") == "technical" or not r.get(gf):
            continue
        out[r[gf]] = out.get(r[gf], 0) + 1
    return dict(sorted(out.items()))


def board_order(sheet, field):
    """The groups of a field as the board shows them: the declared ones in their order (a group added on the board
    stays while it is empty), then the other values in order: numbers by value (doses 0.3, 3, 30), then words."""
    declared = list((sheet.get("levels") or {}).get(field) or [])
    used = sorted({sheet["rows"][s].get(field, "") for s in sheet["samples"]} - {""} - set(declared), key=_natural)
    return declared + used


def _natural(v):
    try:
        return (0, float(v), v)
    except ValueError:
        return (1, 0.0, v.lower())


def values(sheet, field):
    seen = []
    for s in sheet["samples"]:
        v = sheet["rows"][s].get(field, "")
        if v and v not in seen:
            seen.append(v)
    if field == "control":
        return list(CONTROL_ROLES)
    if field == "replicate":
        return list(REPLICATES)
    return seen


# ------------------------------------------------------------------ checks
def _role(field, value):
    v = str(value or "").strip()
    if field == "control":
        low = {r.lower(): r for r in CONTROL_ROLES}
        return low.get(v.lower(), v)
    if field == "replicate":
        return v.lower()
    return v


def _value(sheet, field, value):
    v = "" if value is None else str(value)
    if "\n" in v or "\r" in v:
        raise SheetError("a label is one line")
    v = v.strip()
    if len(v) > MAX_VALUE:
        raise SheetError(f"a label is at most {MAX_VALUE} characters")
    if field == "control":
        v = _role(field, v or "none")
        if v not in CONTROL_ROLES:
            raise SheetError(f"the control role is one of {', '.join(CONTROL_ROLES)}")
    elif field == "replicate":
        v = _role(field, v or "biological")
        if v not in REPLICATES:
            raise SheetError("the replicate type is biological or technical")
    return v


def _field(sheet, name):
    """The sheet's own name for a field (case-insensitive; 'group' means the compared field, 'role' the control
    role, 'subject' the pair), or SheetError."""
    n = str(name or "").strip()
    low = n.lower()
    for f in list(sheet["fields"]) + list(ROLE_FIELDS):
        if f.lower() == low or ROLE_LABELS.get(f, "").lower() == low:
            return f
    alias = {"role": "control", "control": "control", "subject": "pair", "replicates": "replicate",
             "unit": "units", "condition": sheet.get("group_field"), "group": sheet.get("group_field")}.get(low)
    if alias:
        return alias
    raise SheetError(f"“{n}” is not a column of this sheet (columns: {', '.join(sheet['fields'] + list(ROLE_FIELDS))})")


def _sample(sheet, name):
    n = str(name or "").strip()
    if n in sheet["rows"]:
        return n
    hit = [s for s in sheet["samples"] if s.lower() == n.lower()]
    if len(hit) == 1:
        return hit[0]
    raise SheetError(f"“{n}” is not a sample of this analysis")


def _new_field_name(sheet, name, old=None):
    n = re.sub(r"\s+", " ", str(name or "")).strip()
    if not FIELD_RE.match(n):
        raise SheetError("a column name is 1 to 40 letters, digits, spaces or . _ - / +")
    if n.lower() in RESERVED or n.lower() in ROLE_FIELDS or n.lower() in {x.lower() for x in ROLE_LABELS.values()}:
        raise SheetError(f"“{n}” is a built-in column")
    if n.lower() == "group":
        raise SheetError("name the column for what it holds (genotype, treatment, timepoint…); the groups compared are "
                         "chosen with “Compare by”")
    if any(f.lower() == n.lower() and f != old for f in sheet["fields"]):
        raise SheetError(f"there is already a column “{n}”")
    return n


# ------------------------------------------------------------------ edits
def apply_ops(sheet, ops, wells=None):
    """Apply edits in order. ops: [{op: set|cell|fill_down|clear|add_field|rename_field|group_field|accept|
    add_value|rename_value|remove_value|paint, ..., via}]. Returns (new sheet, cell changes [{sample, field, old, new,
    via}] net of the original, field_ops).

    The board's column edits are ops on every sample in the column, so they are checked like any other edit:
        add_value {field, value}            a new, empty group (declared, so it stays while empty)
        rename_value {field, value, to}     every sample with value gets to (two groups merge when to exists)
        remove_value {field, value}         every sample with value is not assigned any more
        paint {field, wells, value}         the samples in the painted wells get value ('' clears); wells that hold
                                            no sample of this sheet (standards, blanks) are left out
    """
    sh = copy.deepcopy(sheet)
    sh["levels"] = copy.deepcopy(sheet.get("levels") or {})
    orig = copy.deepcopy(sheet["rows"])
    renamed = {}                     # new field name -> original name (so a renamed column's changes compare right)
    touched, field_ops, vias = set(), [], {}
    if not isinstance(ops, list):
        raise SheetError("ops is a list")
    for op in ops:
        if not isinstance(op, dict):
            raise SheetError("each op is an object")
        kind = op.get("op")
        via = str(op.get("via") or ("plate" if kind == "paint" else "sheet"))[:40]
        if kind == "paint":
            op, kind = _painted(sh, op, wells)
        if kind in ("add_value", "rename_value", "remove_value"):
            fop = _group_op(sh, kind, op, touched, vias, via)
            if fop:
                field_ops.append(fop)
            continue
        if kind in ("set", "cell", "clear", "fill_down"):
            f = _field(sh, op.get("field"))
            if f is None:
                raise SheetError("no column is compared yet: name the column")
            names = [op.get("sample")] if kind == "cell" else list(op.get("samples") or [])
            if not names:
                raise SheetError("select at least one sample")
            ss = [_sample(sh, n) for n in names]
            if kind == "fill_down":
                v = sh["rows"][ss[0]].get(f, "")
                targets = ss[1:]
            else:
                # cleared: empty, or the default of a built-in column (control role none, biological)
                v = _canon(sh, f, _value(sh, f, "" if kind == "clear" else op.get("value")))
                targets = ss
            for s in targets:
                sh["rows"][s][f] = v
                touched.add((s, f))
                vias[(s, f)] = via
        elif kind == "add_field":
            n = _new_field_name(sh, op.get("field"))
            sh["fields"].append(n)
            for s in sh["samples"]:
                sh["rows"][s][n] = ""
            field_ops.append({"op": "add_field", "field": n, "via": via})
        elif kind == "rename_field":
            old = _field(sh, op.get("field"))
            if old in ROLE_FIELDS:
                raise SheetError("built-in columns keep their names")
            n = _new_field_name(sh, op.get("to"), old=old)
            if n == old:
                continue
            sh["fields"] = [n if f == old else f for f in sh["fields"]]
            for s in sh["samples"]:
                sh["rows"][s][n] = sh["rows"][s].pop(old, "")
            if sh.get("group_field") == old:
                sh["group_field"] = n
            sh["suggested"] = {s: [n if f == old else f for f in fs] for s, fs in sh.get("suggested", {}).items()}
            if old in sh["levels"]:
                sh["levels"][n] = sh["levels"].pop(old)
            touched = {(s, n if f == old else f) for s, f in touched}
            vias = {(s, n if f == old else f): v for (s, f), v in vias.items()}
            renamed[n] = renamed.pop(old, old)
            field_ops.append({"op": "rename_field", "field": old, "to": n, "via": via})
        elif kind == "group_field":
            f = op.get("field")
            f = None if f in (None, "") else _field(sh, f)
            if f in ROLE_FIELDS:
                raise SheetError("groups are compared by a condition column")
            if f != sh.get("group_field"):
                field_ops.append({"op": "group_field", "field": f, "from": sh.get("group_field"), "via": via})
            sh["group_field"] = f
        elif kind == "accept":
            names = op.get("samples")
            ss = sh["samples"] if names is None else [_sample(sh, n) for n in names]
            only = set(op["fields"]) if op.get("fields") else None
            n0 = sum(len(v) for v in sh.get("suggested", {}).values())
            for s in ss:
                keep = [f for f in sh.get("suggested", {}).get(s, []) if only is not None and f not in only]
                sh.setdefault("suggested", {})[s] = keep
            n1 = sum(len(v) for v in sh["suggested"].values())
            if n0 != n1:
                field_ops.append({"op": "accept", "cells": n0 - n1, "via": via})
        else:
            raise SheetError(f"unknown op {kind!r}")
    # an edited cell is the scientist's now: no longer suggested
    sug = {}
    for s, fs in (sh.get("suggested") or {}).items():
        keep = [f for f in fs if (s, f) not in touched]
        if keep:
            sug[s] = keep
    sh["suggested"] = sug
    # a declared group that no sample uses any more stays (the board keeps its empty column); a field that is gone
    # takes its groups with it
    sh["levels"] = {f: vs for f, vs in sh["levels"].items() if f in sh["fields"] and vs}
    changes = []
    for s in sh["samples"]:
        for f in sh["fields"] + list(ROLE_FIELDS):
            o = orig[s].get(renamed.get(f, f), "")
            n = sh["rows"][s].get(f, "")
            if (s, f) in touched and o != n:
                changes.append({"sample": s, "field": f, "old": o, "new": n, "via": vias.get((s, f), "sheet")})
    return sh, changes, field_ops


def _painted(sh, op, wells):
    """A paint op as the set (or clear) of the samples in its wells, in the order painted."""
    f = _field(sh, op.get("field"))
    if f is None:
        raise SheetError("no column is compared yet: name the column")
    if not wells:
        raise SheetError("this analysis has no plate map")
    names = []
    for w in op.get("wells") or []:
        w = str(w).strip().upper()
        if w not in wells:
            raise SheetError(f"{w} is not a well of the plate map")
        n = wells[w]
        if n in sh["rows"] and n not in names:
            names.append(n)
    if not names:
        raise SheetError("none of these wells holds a sample of this analysis (standards and blanks are not labeled)")
    value = str(op.get("value") or "").strip()
    return {**op, "field": f, "samples": names}, ("set" if value else "clear")


def _group_op(sh, kind, op, touched, vias, via):
    """add_value, rename_value or remove_value on sh (in place): the declared groups and every sample in the group.
    Returns the field op to record, or None when nothing changes."""
    f = _field(sh, op.get("field"))
    if f is None or f not in sh["fields"]:
        raise SheetError("groups are the values of a condition column")
    order = board_order(sh, f)
    if kind == "add_value":
        v = _value(sh, f, op.get("value"))
        if not v:
            raise SheetError("name the new group")
        if any(x.lower() == v.lower() for x in order):
            raise SheetError(f"there is already a group “{v}” in {f}")
        sh["levels"][f] = order + [v]
        return {"op": "add_value", "field": f, "value": v, "via": via}
    want = str(op.get("value") or "").strip().lower()
    old = next((x for x in order if x.lower() == want), None)
    if old is None:
        raise SheetError(f"there is no group “{op.get('value')}” in {f}")
    if kind == "rename_value":
        new = _value(sh, f, op.get("to"))
        if not new:
            raise SheetError("name the group")
        new = next((x for x in order if x.lower() == new.lower() and x != old), new)   # an existing group: merged
        if new == old:
            return None
        sh["levels"][f] = list(dict.fromkeys(new if x == old else x for x in order))
    else:
        new = ""
        sh["levels"][f] = [x for x in order if x != old]
    for s in sh["samples"]:
        if sh["rows"][s].get(f, "") == old:
            sh["rows"][s][f] = new
            touched.add((s, f))
            vias[(s, f)] = via
    return {"op": kind, "field": f, "value": old, **({"to": new} if kind == "rename_value" else {}), "via": via}


def validate_changes(sheet, changes):
    """Changes proposed against the sheet: each names an existing sample and column and a value the column takes.
    Returns [{sample, field, old, new}] without the ones that change nothing; any other change is refused whole."""
    if not isinstance(changes, list):
        raise SheetError("the changes are a list")
    out, seen = [], set()
    for c in changes:
        if not isinstance(c, dict):
            raise SheetError("each change is {sample, field, new}")
        s = _sample(sheet, c.get("sample"))
        f = _field(sheet, c.get("field"))
        if f is None:
            raise SheetError("no column is compared yet: name the column")
        new = c.get("new", c.get("value"))
        if new is None:
            raise SheetError(f"no new value for {s}")
        new = _canon(sheet, f, _value(sheet, f, new))
        old = sheet["rows"][s].get(f, "")
        if (s, f) in seen:
            raise SheetError(f"{s} · {f} is changed twice")
        seen.add((s, f))
        if new != old:
            out.append({"sample": s, "field": f, "old": old, "new": new})
    return out


def _canon(sheet, field, value):
    """A value as the column already spells it (wt -> WT)."""
    for v in values(sheet, field):
        if v.lower() == value.lower():
            return v
    return value


def describe(sheet, changes):
    """One sentence for the assistant's proposal: 'Changing 2 labels: m3, m4 → WT (genotype). Groups: WT 4 · KO 4.'"""
    if not changes:
        return "Nothing to change: the sheet already says that."
    by = {}
    for c in changes:
        by.setdefault((c["field"], c["new"]), []).append(c["sample"])
    parts = [f"{', '.join(ss)} → {new or 'empty'} ({ROLE_LABELS.get(f, f)})" for (f, new), ss in by.items()]
    n = len(changes)
    text = f"Changing {n} label{'s' if n != 1 else ''}: " + "; ".join(parts) + "."
    after = copy.deepcopy(sheet)
    for c in changes:
        after["rows"][c["sample"]][c["field"]] = c["new"]
    g = groups(after)
    if g and any(c["field"] in (sheet.get("group_field"), "control", "replicate") for c in changes):
        text += " The groups become " + " · ".join(f"{k} {v}" for k, v in g.items()) + "."
    return text


# ------------------------------------------------------------------ the assistant: rules (no model)
STOP = {"the", "samples", "sample", "mice", "mouse", "wells", "well", "lanes", "lane", "and", "also", "both", "too",
        "files", "file", "animals", "donors", "replicates", "of", "for", "to", "are", "is", "please", "&", "+", "s",
        "plus", "as"}
CUT = re.compile(r"(,|;|\.\s|\.$|\s+too\b|\s+as well\b|\s+instead\b|\s+because\b|\s+since\b|\s+not\b|\s+—|\s+-\s|"
                 r"\s+\(|\s+but\b|\s+so\b|\s+now\b)", re.I)
SET_PATTERNS = [
    # set genotype of m3 and m4 to WT / change the treatment for m1 to vehicle
    re.compile(r"^(?:please\s+)?(?:set|change|make|label)\s+(?:the\s+)?(?P<field>.+?)\s+(?:of|for)\s+(?P<samples>.+?)"
               r"\s+(?:to|=|as|into)\s+(?P<value>.+)$", re.I),
    # set genotype to WT for m3 and m4
    re.compile(r"^(?:please\s+)?(?:set|change|make)\s+(?:the\s+)?(?P<field>.+?)\s+(?:to|=)\s+(?P<value>.+?)\s+"
               r"(?:for|of|on)\s+(?P<samples>.+)$", re.I),
    # m5's genotype is KO
    re.compile(r"^(?P<samples>.+?)['’]s?\s+(?P<field>[\w .\-/+]+?)\s+(?:is|are|should be|=)\s+(?P<value>.+)$", re.I),
    # the genotype of m3 is WT
    re.compile(r"^(?:the\s+)?(?P<field>[\w .\-/+]+?)\s+of\s+(?P<samples>.+?)\s+(?:is|are|should be|=)\s+"
               r"(?P<value>.+)$", re.I),
    # change m5's genotype to KO
    re.compile(r"^(?:please\s+)?(?:set|change|make)\s+(?P<samples>.+?)['’]s?\s+(?P<field>[\w .\-/+]+?)\s+(?:to|=)\s+"
               r"(?P<value>.+)$", re.I),
    # mark m2 as blank
    re.compile(r"^(?:please\s+)?(?:mark|label|set|make)\s+(?P<samples>.+?)\s+(?:as|to)\s+(?:an?\s+)?(?P<value>.+)$",
               re.I),
    # m3 and m4 are WT too
    re.compile(r"^(?P<samples>.+?)\s+(?:are|is|should be|were|was)\s+(?:all\s+|also\s+|actually\s+|really\s+|in\s+)?"
               r"(?:an?\s+|the\s+)?(?P<value>.+)$", re.I),
]


def _samples_in(sheet, text):
    """The samples a phrase names ('m3 and m4', 'm1-m4', 'm1 to m4', 'all', 'all KO'), or SheetError for a name
    that is not a sample here."""
    t = text.strip()
    low = t.lower()
    if re.fullmatch(r"(all|every|each)(\s+(the\s+)?(samples?|mice|wells|lanes|rows))?", low):
        return list(sheet["samples"])
    m = re.fullmatch(r"(?:all|every)\s+(?:the\s+)?(.+?)(?:\s+(?:samples|mice|ones|wells))?", t, re.I)
    if m and not any(x.lower() == m.group(1).lower() for x in sheet["samples"]):
        val = m.group(1).strip()
        hit = [s for s in sheet["samples"] if any(v.lower() == val.lower() for f, v in sheet["rows"][s].items()
                                                  if f in sheet["fields"])]
        if hit:
            return hit
    t = re.sub(r"\s+(?:to|through|thru)\s+", "-", t)
    toks = [x for x in re.split(r"[,\s]+|\band\b|&|\+", t) if x and x.lower() not in STOP]
    out = []
    for tok in toks:
        tok = tok.strip(" .'\"“”’")
        if not tok or tok.lower() in STOP:
            continue
        rng = re.fullmatch(r"([A-Za-z_]*)(\d+)\s*[-–]\s*([A-Za-z_]*)(\d+)", tok)
        if rng and (not rng.group(3) or rng.group(3).lower() == rng.group(1).lower()):
            a, b = int(rng.group(2)), int(rng.group(4))
            names = [s for s in sheet["samples"] if re.fullmatch(re.escape(rng.group(1)) + r"0*(\d+)", s, re.I)
                     and a <= int(re.fullmatch(re.escape(rng.group(1)) + r"0*(\d+)", s, re.I).group(1)) <= b]
            if not names:
                raise SheetError(f"no samples {tok} in this analysis")
            out += [n for n in names if n not in out]
            continue
        s = _sample(sheet, tok)
        if s not in out:
            out.append(s)
    if not out:
        raise SheetError("name the samples, e.g. “m3 and m4 are WT”")
    return out


def _clean_value(v):
    v = CUT.split(v.strip(), maxsplit=1)[0]
    return v.strip().strip("\"'“”‘’").strip()


def _field_for_value(sheet, value):
    v = value.lower()
    hits = [f for f in sheet["fields"] if any(x.lower() == v for x in values(sheet, f))]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        if v in {r.lower() for r in CONTROL_ROLES if r != "none"}:
            return "control"
        if v in REPLICATES or v in ("technical replicate", "biological replicate"):
            return "replicate"
        if len(sheet["fields"]) == 1:
            return sheet["fields"][0]
        if sheet.get("group_field") and not any(values(sheet, f) for f in sheet["fields"]):
            return sheet["group_field"]
    raise SheetError(f"say which column “{value}” goes in, e.g. “set "
                     f"{(sheet.get('group_field') or (sheet['fields'] or ['genotype'])[0])} of m3 to {value}”")


def propose_rules(sheet, text):
    """Read simple corrections without a model: '<samples> are <value>', 'set <field> of <samples> to <value>',
    '<sample>'s <field> is <value>', 'mark <samples> as <value>'. Statements may be joined with ';' or '. '.
    Returns {changes, message} or raises SheetError with what to write instead."""
    text = (text or "").strip()
    if not text:
        raise SheetError("write a correction, e.g. “m3 and m4 are WT”")
    statements = [s for s in re.split(r";|\.\s+|\n+", text) if s.strip()]
    changes, errors = [], []
    for st in statements:
        st = st.strip().rstrip(".!")
        got = None
        for pat in SET_PATTERNS:
            m = pat.match(st)
            if not m:
                continue
            try:
                samples = _samples_in(sheet, m.group("samples"))
                value = _clean_value(m.group("value"))
                if value.lower() in ("technical replicate", "technical replicates"):
                    value = "technical"
                if value.lower() in ("biological replicate", "biological replicates"):
                    value = "biological"
                if not value:
                    raise SheetError("say the new value")
                field = _field(sheet, m.group("field")) if "field" in m.groupdict() and m.group("field") \
                    else _field_for_value(sheet, value)
                got = [{"sample": s, "field": field, "new": value} for s in samples]
                break
            except SheetError as e:
                errors.append(str(e))
                continue
        if got is not None:
            changes += [c for c in got if not any(c["sample"] == x["sample"] and c["field"] == x["field"]
                                                  for x in changes)]
    if not changes:
        raise SheetError(errors[0] if errors else
                         "I could not read that as a change; try “m3 and m4 are WT” or “set treatment of m1 to vehicle”")
    checked = validate_changes(sheet, changes)
    return {"changes": checked, "message": describe(sheet, checked)}


# ------------------------------------------------------------------ the assistant: the model
SYSTEM = """You correct a table of sample labels for a lab analysis. The scientist describes a correction in words;
you reply with the cell changes only, as JSON and nothing else:
{"changes": [{"sample": "<sample name>", "field": "<column name>", "new": "<new value>"}], "message": "<one short
sentence saying what changes>"}
Rules: use only sample names and column names that are in the table, spelled as there; reuse the table's spelling of
a value when it already has it (WT, not wild type, if the column says WT); change only what the scientist asks; the
control role column takes none, unstained, FMO, isotype, blank or standard; the replicate column takes biological or
technical. If the request is unclear or names a sample or column that is not in the table, reply
{"changes": [], "message": "<what is unclear>"}."""


def model_messages(sheet, text):
    cols = sheet["fields"] + list(ROLE_FIELDS)
    table = [{"sample": s, **{f: sheet["rows"][s].get(f, "") for f in cols}} for s in sheet["samples"]]
    user = (f"Columns: {', '.join(cols)}" + (f" (groups are compared by {sheet['group_field']})"
                                             if sheet.get("group_field") else "")
            + "\nTable:\n" + "\n".join(json.dumps(r) for r in table) + f"\n\nCorrection: {text.strip()}")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def parse_model_reply(sheet, content):
    """The model's reply as checked changes: {changes, message}. SheetError if it is not the JSON asked for, or names a
    sample or column the sheet does not have (the whole proposal is refused then)."""
    t = (content or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < i:
        raise ReplyFormatError("the model did not reply with the JSON asked for")
    try:
        d = json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        raise ReplyFormatError("the model's reply is not valid JSON") from None
    if not isinstance(d, dict) or not isinstance(d.get("changes"), list):
        raise ReplyFormatError("the model's reply has no list of changes")
    if not d["changes"]:
        raise SheetError(str(d.get("message") or "the model proposed no change"))
    checked = validate_changes(sheet, d["changes"])
    return {"changes": checked, "message": describe(sheet, checked), "model_message": str(d.get("message") or "")[:300]}
