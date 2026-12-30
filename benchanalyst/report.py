"""The interpreter's guard rails: citations in, unsupported numbers out.

The model writes its report with numbers as citations, `[[artifact_id]]`;
`render` substitutes the stored value. `check` finds every number written
out by hand and accepts it only if it is a stored value (within the rounding
it was printed at), appears in the experiment sheet the user wrote (a
dilution, a wavelength), or is a small count such as "4 mice". Anything else
is rejected and sent back to the model.
"""

import math
import re

from .artifacts import ArtifactStore, fmt_number

CITE_RE = re.compile(r"\[\[([^\[\]]+?)\]\]")
# a number not glued to letters, underscores or other digits: excludes CD45.1,
# subject_05, FL3-H, S01, 4PL, IL-6
NUM_RE = re.compile(r"(?<![\w.\-/])(-?\d+(?:,\d{3})*(?:\.\d+)?)(\s?%)?(?![\w]|\.\d)")
SMALL_COUNT = 12
CUSTOM_PREFIX = "custom/"     # results of custom analysis steps (custom_step.py): accepted, tagged, not validated
CUSTOM_MARK = "†"        # the dagger after a custom value; the report's custom-steps section explains it


def is_custom(aid):
    return str(aid).startswith(CUSTOM_PREFIX)


def render(text, store: ArtifactStore):
    """Return (rendered text, missing ids). Values of custom steps carry a dagger."""
    missing = []

    def sub(m):
        aid = m.group(1).strip()
        a = store.get(aid)
        if a is None:
            missing.append(aid)
            return f"[[{aid}: NOT FOUND]]"
        mark = CUSTOM_MARK if is_custom(aid) else ""
        if a.kind == "number":
            return fmt_number(a.value, a.unit) + mark
        if a.kind == "text":
            return str(a.value) + mark
        return f"[{a.label or aid}]({a.path})" + mark
    return CITE_RE.sub(sub, text), missing


LOOSE_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def norm_num(s):
    """Canonical spelling of a number token: no thousands commas, no trailing zeros ('100.0' -> '100')."""
    s = str(s).replace(",", "")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.lstrip("+") or "0"


def numbers_in(text):
    """Every number token in a tool result, as printed (including ones inside keys like
    falls_below_25pct). Matching against these is exact, so an invented value does not pass by
    landing near one of the hundreds of numbers a channel summary prints."""
    return {norm_num(m.group(0)) for m in LOOSE_NUM_RE.finditer(text or "")}


# Conventional method constants a report states as such, not results: accepted only in their own context, so an
# invented number elsewhere is still refused. (A strong calling model writes "the 95% CI" or "within 90-110%" as a
# matter of course, and was refused for it: Claude-called runs, 2026-12-11.)
_CI_AFTER = re.compile(r"^\s*%?\s*(CI|confidence|credible|prediction)\b", re.I)
_THRESH_BEFORE = re.compile(r"(\bp|α|alpha|FDR|\bq|padj|adj(?:usted)?\.?\s*p|significance(?: level)?)\s*(?:value)?\s*"
                            r"(?:<|≤|<=|=|of|at)\s*$", re.I)
_R2_BEFORE = re.compile(r"R\s*(?:²|\^?2)\s*(?:>|≥|>=|of at least|at least)\s*$", re.I)
_EFF_RANGE = re.compile(r"\b90\s*(?:%\s*)?(?:–|-|to)\s*110\s*%", re.I)


def method_constant(v, before, after, raw=None):
    """v (a number in the report) is a stated method constant: a confidence level, a significance threshold, an R²
    acceptance cut-off, or the 90-110% qPCR efficiency range."""
    if v in (80, 90, 95, 99, 99.9) and _CI_AFTER.match(after):
        return True
    if v in (0.1, 0.05, 0.01, 0.001, 0.25) and _THRESH_BEFORE.search(before):
        return True
    if v in (0.95, 0.98, 0.99) and _R2_BEFORE.search(before):
        return True
    if v in (90, 110) and _EFF_RANGE.search(before[-12:] + (raw or str(int(v))) + after[:6]) and \
            re.search(r"efficien", before + after, re.I):
        return True
    return False


def check(text, store: ArtifactStore, sheet_text="", seen=()):
    """Return a dict: cited ids, missing ids, unsupported numbers, matched hand-written numbers, and `custom`: the
    custom-step artifacts the report uses (accepted like any stored value, and tagged).

    seen: numbers that appeared in this run's tool results. A hand-written number that matches
    one (at the precision written) is computed output too, so it is accepted, though weaker than
    a citation: it is listed under `from_tool_output`."""
    cited = [m.group(1).strip() for m in CITE_RE.finditer(text)]
    missing = [c for c in cited if store.get(c) is None]
    bare = CITE_RE.sub(" ", text)
    bare = re.sub(r"`[^`]*`", " ", bare)        # code spans: file names, column names
    sheet_nums = {_to_float(m.group(1)) for m in NUM_RE.finditer(sheet_text or "")}
    values = [(a.id, a.value, a.unit) for a in store.numbers() if a.value is not None
              and math.isfinite(a.value)]
    unsupported, matched, from_output = [], [], []
    seen = set(seen)
    for m in NUM_RE.finditer(bare):
        raw = m.group(0).strip()
        v = _to_float(m.group(1))
        if v is None:
            continue
        if float(v).is_integer() and 0 <= v <= SMALL_COUNT and not m.group(2):
            continue
        if v in sheet_nums:
            continue
        if method_constant(v, bare[max(0, m.start() - 40): m.start()], bare[m.end(): m.end() + 30], raw):
            continue
        hit = _match(v, m.group(1), values)
        if hit:
            matched.append({"text": raw, "artifact": hit})
        elif norm_num(m.group(1)) in seen:
            from_output.append({"text": raw})
        else:
            ctx = bare[max(0, m.start() - 40): m.end() + 20].replace("\n", " ")
            unsupported.append({"text": raw, "context": ctx.strip()})
    custom = sorted({c for c in cited if is_custom(c) and store.get(c) is not None}
                    | {h["artifact"] for h in matched if is_custom(h["artifact"])})
    return {"cited": cited, "missing": missing, "unsupported": unsupported, "matched": matched,
            "from_tool_output": from_output, "custom": custom}


def tool_output_note(chk, limit=40):
    """The report's note on numbers accepted only because a tool result showed them (check()'s from_tool_output):
    computed by a tool, but not cited, so the reader cannot follow them to a stored result. Empty when none."""
    items = list(dict.fromkeys(x["text"] for x in (chk or {}).get("from_tool_output") or []))
    if not items:
        return ""
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ("\n## Numbers matched to tool output only\n\nThese numbers appeared in a tool's output during the "
            "analysis but are not cited to a stored result, so they cannot be traced to one: "
            + ", ".join(f"`{t}`" for t in items[:limit]) + more + ".\n")


def _to_float(s):
    try:
        return float(s.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _match(v, text, values):
    """A stored value that prints as `text` at the precision it was written with."""
    decimals = len(text.split(".")[1]) if "." in text else 0
    tol = 0.5 * 10 ** (-decimals) + 1e-9
    best = None
    for aid, val, _unit in values:
        if abs(val - v) <= tol or (abs(v) > 0 and abs(val - v) / abs(v) < 0.005 and decimals == 0
                                   and abs(v) >= 100):
            if best is None:
                best = aid
    return best


def findings_section(ws):
    """The data-quality section every report ends with, written by the harness."""
    lines = ["## Data-quality findings", ""]
    if not ws.findings.items:
        lines.append("No data-quality problems were found by the checks that ran.")
    for f in ws.findings.items:
        k = ws.findings.key(f)
        how = ws.findings.acknowledged.get(k)
        lines.append(f"- **{f.severity.upper()}** `{f.code}` ({', '.join(map(str, f.samples)) or 'all'}): "
                     f"{f.message}" + (f" *Handling:* {how}" if how else ""))
    if ws.excluded:
        lines += ["", "Excluded samples: " + "; ".join(f"{s} ({r})" for s, r in ws.excluded.items())]
    return "\n".join(lines) + "\n"
