"""Statistics checks: a log of every hypothesis test a run makes, findings about how the tests were used, and a lint
of the statistics language in the report.

The test log (`ws.stats_tests`, saved as `<run>/stats_tests.json`) records each test when it is run: compare_groups
logs itself with the values, groups and design; any other tool that stores a p-value (qPCR, survival, tumour growth,
custom steps, ...) is picked up after the call by `note_tests`, from the artifact store and the artifact's
provenance. Each entry keeps the samples tested and the samples excluded at that moment, so later exclusions and
re-tests can be seen. An assay that runs stats.compare itself (qPCR) hands its per-sample values over with
`register_assay_test`, so the per-sample checks below apply to it too; a tool that adjusts its own family of tests
(multiplex_compare_groups across analytes) marks them with `mark_corrected`, and they leave the session's family.

`audit(ws)` is a verifier hook. Its findings (all must be acknowledged at warn or block, like any other):

- stats.multiple_comparisons (info; warn once the report presents two or more of the tests and names no
  correction, which also refuses finish once): two or more family-level tests and no correction across them. Holm
  and BH adjusted p-values are stored as stats/session/<name>/p_holm and p_bh. Tests that already carry an FDR or
  adjusted p (omics DE tables, gene sets, Holm-adjusted pairwise log-rank) are not part of the family.
- stats.test_switching (warn): the same value tested more than once with other designs or subsets.
- stats.exclusion_after_test (warn; info when a data-quality finding names the sample): a sample tested and then
  excluded.
- stats.pseudoreplication (warn, block when fewer than 3 independent units would remain): n counts cells, wells,
  technical replicates or several samples of one subject as independent.
- stats.assumption_sensitive (warn): the parametric and rank / permutation results disagree about p < 0.05, a
  normality test fails with n < 15, or one outlier (> 3 MAD) decides the result.
- stats.assumption_untestable (info): the only disagreement is a rank or permutation test that cannot reach
  p < 0.05 at this n (3 vs 3): the p-value rests on normality.
- stats.small_n (info): 3-5 per group.
- stats.bounded_scale (info; warn for qPCR fold changes): percentages near 0 or 100, ratios or fold changes tested
  on the raw scale (a test run with a log or logit transform is not flagged).

`lint_report(report, ws)` / `finish_check(ws, report)`: deterministic checks of the report's statistics language,
called from finish. Significance claimed with no test result cited, and p = 0, refuse finish once; the rest go to a
"Statistics notes" section of the report.
"""

import json
import math
import re

import numpy as np

from . import stats as stats_mod
from .artifacts import clean_id_part
from .findings import Finding

CODES = {"stats.multiple_comparisons", "stats.test_switching", "stats.exclusion_after_test",
         "stats.pseudoreplication", "stats.assumption_sensitive", "stats.assumption_untestable", "stats.small_n",
         "stats.bounded_scale"}
ALPHA = 0.05
P_NAMES = {"p", "pvalue", "p_value", "pval"}
P_SUFFIXES = tuple("/" + n for n in P_NAMES)     # a quick filter: stores can hold many thousands of results
# a p artifact with one of these next to it already belongs to a corrected family (DE tables, gene sets, pairwise)
CORRECTED_SIBLINGS = ("fdr", "p_adj", "padj", "p_holm", "q", "qvalue", "p_bh", "fdr_bh")
# ID segments of p-values that are model checks or bookkeeping, not hypotheses of interest
NOT_A_HYPOTHESIS = {"zph", "normality_p", "sensitivity", "session", "baseline", "lrt", "wald", "score",
                    "f_test_p", "pairwise"}
SUBJECT_FIELDS = ("subject", "animal", "mouse", "rat", "fish", "donor", "patient", "individual", "participant",
                  "subject_id", "animal_id", "mouse_id", "donor_id", "patient_id", "individual_id")
UNIT_WORDS = ("cell", "cells", "roi", "rois", "nucleus", "nuclei", "event", "events", "spot", "spots", "fov",
              "field", "fields", "well", "wells")
UNIT_NAME_RE = re.compile(r"(?:^|[_\-\s.])(cell|roi|nucleus|nuclei|event|spot|fov|field|well|techrep|tech|tr)"
                          r"[_\-\s.]?\d+", re.I)
PARAMETRIC = ("two_group", "multi_group", "paired", "repeated")


# ------------------------------------------------------------------ the session test log
def tests(ws):
    """The session's test log (a list of entries), created on first use."""
    return ws.__dict__.setdefault("stats_tests", [])


def _seen(ws):
    return ws.__dict__.setdefault("_stats_seen", {})


def _save(ws):
    try:
        (ws.out_dir / "stats_tests.json").write_text(json.dumps(tests(ws), indent=1, default=_json_default))
    except (OSError, AttributeError, TypeError):
        pass


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    return str(o)


def _f(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def log_test(ws, name, p_id, tool, value_id, group_field, design, test, groups, subjects, order, values, result):
    """Record one compare_groups test (called by compare_groups itself)."""
    log = tests(ws)
    p = _f(result.get("p")) if result.get("tested") else None
    log.append({
        "seq": len(log) + 1, "tool": tool, "name": name, "p_id": p_id, "value_id": value_id,
        "group_field": group_field, "design": design, "test": test, "order": list(order or []),
        "samples": sorted(s for s in values if s in groups), "groups": {s: str(g) for s, g in groups.items()},
        "subjects": {s: str(v) for s, v in (subjects or {}).items()},
        "values": {s: float(v) for s, v in values.items()}, "excluded_at_test": sorted(ws.excluded),
        "tested": bool(result.get("tested")), "p": p, "n": dict(result.get("n") or {}),
        "sensitivity": {k: v for k, v in (result.get("sensitivity") or {}).items()},
        "normality": dict(result.get("normality") or {}), "min_attainable_p": result.get("min_attainable_p"),
        "transform": (result.get("transform") or {}).get("transform"),
        "censored": {k: v for k, v in (result.get("censored") or {}).items() if k in ("method", "samples")} or None,
        "df_option": result.get("df_option"), "family": True, "corrected": False})
    if p_id:
        _seen(ws)[p_id] = p
    _save(ws)


def mark_corrected(ws, p_ids, method):
    """The tests whose p-values a tool has adjusted together (e.g. multiplex_compare_groups across analytes) are a
    corrected family: they leave the session's multiple-comparison family."""
    ids = set(p_ids)
    for e in tests(ws):
        if e.get("p_id") in ids:
            e["corrected"], e["correction"] = True, method
    _save(ws)


def register_assay_test(store, p_id, values, groups, design, result, sample_value_id=None, check_key=None):
    """An assay tool that runs stats.compare itself (qPCR) hands the per-sample values here, so the test log entry
    note_tests makes for p_id carries them and the per-sample checks (assumptions, outliers, pseudoreplication,
    scale) apply to it as to compare_groups. Kept on the store (the assay sessions have no workspace)."""
    reg = store.__dict__.setdefault("_assay_tests", {})
    reg[p_id] = {"values": {str(k): float(v) for k, v in values.items() if k in groups},
                 "groups": {str(k): str(g) for k, g in groups.items() if k in values}, "design": design,
                 "test": result.get("test"), "n": dict(result.get("n") or {}),
                 "sensitivity": dict(result.get("sensitivity") or {}),
                 "normality": dict(result.get("normality") or {}),
                 "min_attainable_p": result.get("min_attainable_p"),
                 "transform": (result.get("transform") or {}).get("transform"),
                 "sample_value_id": sample_value_id, "check_key": check_key}


def _is_p_id(aid):
    segs = aid.split("/")
    last = segs[-1].lower()
    if last in P_NAMES:
        return True
    return segs[0] == "custom" and (last.endswith("_p") or last.endswith("_pvalue"))


def note_tests(ws, tool=None):
    """Log the p-values tools stored since the last call (every tool call goes through tools.execute, which calls
    this). Never raises: a failure here must not fail the tool call."""
    try:
        _note_tests(ws, tool)
    except Exception:  # noqa: BLE001
        pass


def _note_tests(ws, tool):
    store, seen, log = ws.store, _seen(ws), tests(ws)
    added = False
    for aid, a in list(store.items.items()):
        if not (aid.endswith(P_SUFFIXES) or aid.startswith("custom/")) or a.kind != "number" or not _is_p_id(aid):
            continue
        p = _f(a.value)
        if aid in seen and seen[aid] == p:
            continue
        seen[aid] = p
        if p is None:
            continue
        segs = aid.split("/")
        parent = aid.rsplit("/", 1)[0]
        corrected = any(store.get(f"{parent}/{s}") is not None for s in CORRECTED_SIBLINGS)
        if corrected:                      # omics tables, gene sets, already adjusted families: not logged one by one
            continue
        prov = a.provenance or {}
        log.append({
            "seq": len(log) + 1, "tool": prov.get("tool") or tool or "", "name": clean_id_part(parent),
            "p_id": aid, "value_id": prov.get("value_id") or aid, "group_field": prov.get("group_field"),
            "design": str(prov.get("design") or prov.get("test") or a.label or ""), "test": a.label,
            "order": [], "samples": sorted(map(str, prov.get("samples") or [])), "groups": {}, "subjects": {},
            "values": {}, "excluded_at_test": sorted(ws.excluded), "tested": True, "p": p, "n": {},
            "sensitivity": {}, "normality": {}, "min_attainable_p": None,
            "family": not any(s.lower() in NOT_A_HYPOTHESIS for s in segs[1:-1]), "corrected": False})
        reg = (store.__dict__.get("_assay_tests") or {}).get(aid)
        if reg:                            # an assay test that handed over its per-sample values
            e = log[-1]
            e.update({k: v for k, v in reg.items() if v is not None})
            e["samples"] = sorted(reg["values"])
        added = True
    if added:
        _save(ws)


def _latest(entries):
    """The most recent entry per (value_id, group_field): the result a report would use."""
    out = {}
    for e in entries:
        out[(e["value_id"], e.get("group_field"))] = e
    return list(out.values())


def _latest_checks(entries):
    """The entries the per-sample checks look at: the latest compare_groups result per value, and the latest assay
    test that carries per-sample values per check_key (one per qPCR target, however many contrasts it has)."""
    out = {}
    for e in entries:
        if e["tool"] == "compare_groups":
            out[("cg", e["value_id"], e.get("group_field"))] = e
        elif e.get("values") and e.get("groups"):
            out[("assay", e.get("check_key") or e["value_id"])] = e
    return list(out.values())


def _vid(e):
    return e.get("sample_value_id") or e["value_id"]


def _fmt_p(p):
    return "n/a" if p is None else (f"{p:.2g}" if p < 0.001 else f"{p:.3g}")


def _label(e):
    return e["name"] if e["tool"] == "compare_groups" else e["p_id"]


# ------------------------------------------------------------------ the verifier hook
def audit(ws):
    note_tests(ws)
    entries = [e for e in tests(ws) if e.get("tested") and e.get("p") is not None]
    found = []
    for check in (_multiple, _switching, _exclusions):
        try:
            found += check(ws, entries)
        except Exception:  # noqa: BLE001 - one broken check must not hide the others
            pass
    for e in _latest_checks(entries):
        for check in (_pseudoreplication, _assumptions, _small_n, _bounded):
            try:
                f = check(ws, e)
            except Exception:  # noqa: BLE001
                f = None
            if f:
                found.append(f)
    _replace_own(ws.findings, found)
    return found


def _replace_own(log, new):
    """This hook's earlier findings that no longer hold are removed (with their acknowledgments)."""
    keys = {log.key(f) for f in new}
    for f in list(log.items):
        if f.code in CODES and log.key(f) not in keys:
            log.items.remove(f)
            log.acknowledged.pop(log.key(f), None)


def _store_number(ws, aid, value, label, prov):
    old = ws.store.get(aid)
    if old is not None and old.kind == "number" and _f(old.value) is not None and abs(old.value - value) < 1e-15:
        return
    ws.store.number(aid, value, "", label, prov)


def _family(ws, entries=None):
    """The session's family-level tests (latest result per value) with their Holm and BH adjusted p-values."""
    if entries is None:
        entries = [e for e in tests(ws) if e.get("tested") and e.get("p") is not None]
    fam = _latest([e for e in entries if e.get("family") and not e.get("corrected")])
    ps = [e["p"] for e in fam]
    return fam, stats_mod.p_adjust(ps, "holm"), stats_mod.p_adjust(ps, "bh")


def _multiple(ws, entries):
    """Two or more tests run: the adjusted p-values are stored and the finding is info. It becomes a warn once the
    report presents two or more of them with no correction (finish_check escalates it)."""
    fam, holm, bh = _family(ws, entries)
    if len(fam) < 2:
        return []
    names = [_label(e) for e in fam]
    prov = {"tool": "stats_audit", "family": [e["p_id"] for e in fam]}
    parts, keep_h, keep_b = [], [], []
    for e, nm, ph, pb in zip(fam, names, holm, bh):
        sid = f"stats/session/{clean_id_part(nm)}"
        _store_number(ws, f"{sid}/p_holm", ph, f"Holm-adjusted p across the session's {len(fam)} tests ({nm})",
                      {**prov, "method": "Holm", "p_id": e["p_id"]})
        _store_number(ws, f"{sid}/p_bh", pb, f"BH-adjusted p across the session's {len(fam)} tests ({nm})",
                      {**prov, "method": "Benjamini-Hochberg", "p_id": e["p_id"]})
        parts.append(f"{nm}: p = {_fmt_p(e['p'])} (Holm {_fmt_p(ph)}, BH {_fmt_p(pb)})")
        if ph < ALPHA:
            keep_h.append(nm)
        if pb < ALPHA:
            keep_b.append(nm)
    key = "stats.multiple_comparisons:" + ",".join(sorted(map(str, names)))
    if key in ws.__dict__.get("_stats_escalated", set()):
        return [Finding(
            "stats.multiple_comparisons", "warn",
            f"The report presents several of the {len(fam)} hypothesis tests run in this analysis with no correction "
            "for testing several hypotheses: " + "; ".join(parts) + f". p < {ALPHA} after Holm (family-wise): "
            f"{', '.join(keep_h) or 'none'}; after BH (false discovery rate): {', '.join(keep_b) or 'none'}. "
            "Report the adjusted p-values (stats/session/<name>/p_holm or p_bh), or say in the report why these are "
            "separate questions fixed in advance.", sorted(names), {"tests": names})]
    return [Finding(
        "stats.multiple_comparisons", "info",
        f"{len(fam)} hypothesis tests were run ({', '.join(names)}) and none is corrected for the others. Holm and BH "
        "adjusted p-values across them are stored as stats/session/<name>/p_holm and p_bh: a report that presents "
        "more than one of these tests should use them or say why the tests are separate questions.",
        sorted(names), {"tests": names})]


def _multiplicity_item(ws, report):
    """A hard lint item when the report presents two or more uncorrected tests and names no correction; the finding
    is escalated to warn so it must be acknowledged."""
    from .report import CITE_RE
    fam, _, _ = _family(ws)
    if len(fam) < 2 or CORRECTION_RE.search(report or ""):
        return None
    cited = {m.group(1).strip() for m in CITE_RE.finditer(report or "")}
    shown = [e for e in fam if e["p_id"] in cited or (e["tool"] == "compare_groups" and any(
        c.startswith(f"stats/{clean_id_part(e['name'])}/") for c in cited))]
    if len(shown) < 2:
        return None
    names = sorted(map(str, (_label(e) for e in fam)))
    key = "stats.multiple_comparisons:" + ",".join(names)
    if key in ws.findings.acknowledged:
        return None
    ws.__dict__.setdefault("_stats_escalated", set()).add(key)
    new = _multiple(ws, [e for e in tests(ws) if e.get("tested") and e.get("p") is not None])
    ws.findings.extend(new)
    return {"rule": "multiple_comparisons", "sentence": "",
            "text": f"the report presents {len(shown)} hypothesis tests ({', '.join(_label(e) for e in shown)}) out "
                    f"of {len(fam)} run, with no correction for multiple tests. Cite the adjusted p-values "
                    "([[stats/session/<name>/p_holm]] or [[stats/session/<name>/p_bh]]), or acknowledge " + key
                    + " with why these are separate questions fixed in advance, and say so in the report."}


def _switching(ws, entries):
    out = []
    by = {}
    for e in entries:
        by.setdefault((e["value_id"], e.get("group_field")), []).append(e)
    excl = set(ws.excluded)
    for (vid, gf), es in by.items():
        variants = []
        for e in es:
            # the same design on the same samples (once the excluded ones are left out) is a re-run, not a switch;
            # the reference group's order matters only for the mixed model, whose reported p is its smallest term's
            # another scale or another handling of censored values is another test
            key = (e["design"], frozenset(set(e["samples"]) - excl),
                   tuple(e.get("order") or ()) if e["design"] == "repeated" else (),
                   e.get("transform") or "none", (e.get("censored") or {}).get("method"),
                   e.get("df_option") or "satterthwaite")
            old = next((i for i, v in enumerate(variants) if v[0] == key), None)
            if old is None:
                variants.append((key, e))
            else:
                variants[old] = (key, e)   # keep the latest result of a re-run
        if len(variants) < 2:
            continue
        lines = [f"{v[1]['test'] or v[1]['design']} on {len(v[1]['samples']) or 'the'} samples"
                 + (f" (order {', '.join(v[1]['order'])})" if v[1].get("order") else "")
                 + (f" ({v[1]['df_option'].replace('_', '-')} df)" if v[1].get("df_option") else "")
                 + f": p = {_fmt_p(v[1]['p'])}" for v in variants]
        out.append(Finding(
            "stats.test_switching", "warn",
            f"{vid} was tested {len(variants)} ways ({'; '.join(lines)}). Choosing among several tests or subsets "
            "after seeing their p-values inflates false positives. Report the test the design fixes (say why it "
            "is the right one) and list the others, or report all of them.",
            [vid], {"results": [{"design": v[1]["design"], "n": len(v[1]["samples"]), "p": v[1]["p"]}
                                for v in variants], "group_field": gf}))
    return out


def _exclusions(ws, entries):
    qc = {str(s) for f in ws.findings.items if not f.code.startswith("stats.") and f.severity in ("warn", "block")
          for s in f.samples}
    per = {}
    for i, e in enumerate(entries):
        new = [s for s in e["samples"] if s in ws.excluded and s not in e["excluded_at_test"]]
        for s in new:
            after = next((x for x in entries[i + 1:] if (x["value_id"], x.get("group_field")) ==
                          (e["value_id"], e.get("group_field")) and s not in x["samples"]), None)
            per.setdefault(s, []).append((e, after))
    out = []
    for s, pairs in per.items():
        bits = []
        for e, after in pairs:
            b = f"{_label(e)}: p = {_fmt_p(e['p'])} with {s}"
            b += (f", p = {_fmt_p(after['p'])} without it" if after else
                  "; it was not re-run without it, so that stored result still includes it")
            bits.append(b)
        sev = "info" if s in qc else "warn"
        why = (f" A data-quality finding names {s}, so the exclusion may follow a rule set in advance; say so."
               if s in qc else " An exclusion decided after seeing a test result can bias it: give the rule that "
               "excludes it (decided before the test), and report the result with and without it.")
        out.append(Finding("stats.exclusion_after_test", sev,
                           f"{s} was excluded ({ws.excluded.get(s)}) after a test that included it had been run ("
                           + "; ".join(bits) + ")." + why, [s],
                           {"tests": [{"p_id": e["p_id"], "p_with": e["p"], "p_without": after["p"] if after else None}
                                      for e, after in pairs]}))
    return out


def _subject_field(ws, samples):
    fields = {}
    for s in samples:
        for k in (ws.conditions.get(s) or {}):
            fields.setdefault(k.lower(), k)
    for f in SUBJECT_FIELDS:
        if f in fields:
            return fields[f]
    return None


def _pseudoreplication(ws, e):
    if e["design"] in ("repeated",) + stats_mod.PAIRED_DESIGNS:
        return None
    samples, groups = e["samples"], e["groups"]
    n = {g: sum(1 for s in samples if groups.get(s) == g) for g in sorted(set(groups.get(s) for s in samples))}
    reasons, units, sev = [], {}, "warn"
    sf = None
    subj = e.get("subjects") or {}
    if not subj:
        sf = _subject_field(ws, samples)
        if sf:
            subj = {s: str(ws.conditions[s][sf]) for s in samples if sf in (ws.conditions.get(s) or {})}
    if subj:
        units = {g: len({subj[s] for s in samples if groups.get(s) == g and s in subj}) for g in n}
        if any(units[g] and n[g] > units[g] for g in n):
            label = sf or "subject"
            reasons.append(f"n per group {n} counts several samples of one {label}: only {units} distinct {label}s. "
                           f"Average the values per {label} first (or use design repeated with subject_field="
                           f"{label}), so n is the number of {label}s")
            if min(v for v in units.values()) < stats_mod.MIN_REPLICATES:
                sev = "block"
    tech = []
    for s in samples:
        for k, v in (ws.conditions.get(s) or {}).items():
            if re.search(r"rep", k, re.I) and re.search(r"tech", str(v), re.I):
                tech.append(s)
    if tech:
        bio = {g: sum(1 for s in samples if groups.get(s) == g and s not in tech) for g in n}
        reasons.append(f"{sorted(tech)} are marked as technical replicates; technical replicates measure the assay, "
                       "not the biological variation. Average them within each biological sample before testing")
        if min(bio.values()) < stats_mod.MIN_REPLICATES:
            sev = "block"
    segs = {x.lower() for x in _vid(e).split("/") if x}
    named = [s for s in samples if UNIT_NAME_RE.search(str(s))]
    if segs & set(UNIT_WORDS) or "per_cell" in _vid(e).lower() or len(named) * 2 >= len(samples) > 0:
        what = sorted(segs & set(UNIT_WORDS)) or ["cell / well / technical replicate"]
        reasons.append(f"the values look like per-{what[0]} measurements (value {_vid(e)}"
                       + (f", samples such as {named[0]}" if named else "") + "). If several come from one animal or "
                       "donor they are not independent: summarise them per animal or donor and test those. If each "
                       "is an independent culture or animal, acknowledge this finding saying so")
    if not reasons:
        return None
    return Finding("stats.pseudoreplication", sev,
                   f"{_label(e)} ({e['test']}): " + "; ".join(reasons) + ".", [_label(e)],
                   {"n": n, "independent_units": units or None, "technical": sorted(tech)})


def _assumptions(ws, e):
    if e["design"] not in PARAMETRIC:
        return None
    p, sens, reasons = e["p"], e.get("sensitivity") or {}, []
    floored = []     # disagreements only because the alternative test is at the smallest p its n allows
    for k, label in (("rank_p", sens.get("rank_test")), ("permutation_p", "the exact permutation test"),
                     ("subject_means_p", sens.get("subject_means_test"))):
        q = _f(sens.get(k))
        if q is None or (p < ALPHA) == (q < ALPHA):
            continue
        r = f"{label or k} gives p = {_fmt_p(q)} where {e['test']} gives p = {_fmt_p(p)}"
        mp = _f(sens.get("rank_min_p")) if k == "rank_p" else _perm_min_p(e) if k == "permutation_p" else None
        if mp is not None and mp >= ALPHA and p < ALPHA and q <= mp * (1 + 1e-9):
            floored.append(f"{label or k} cannot give p below {_fmt_p(mp)} at these sample sizes (it gives "
                           f"{_fmt_p(q)}, its smallest possible value)")
            continue
        if mp is not None and mp >= ALPHA:
            r += (f" (at these sample sizes it cannot give p below {_fmt_p(mp)}, so the result rests on "
                  "the normality assumption, which a few samples cannot check)")
        reasons.append(r)
    small = {g: k for g, k in (e.get("n") or {}).items() if k < 15}
    bad = {g: v for g, v in (e.get("normality") or {}).items() if v is not None and v < ALPHA
           and (g == "differences" or g in small)}
    if bad:
        reasons.append("the Shapiro-Wilk normality test fails for " + ", ".join(
            f"{g} (p = {_fmt_p(v)})" for g, v in bad.items()) + " with fewer than 15 values; consider the rank-based "
            "design or a log transform decided on scale grounds")
    if e["design"] in ("two_group", "multi_group") and e.get("values") and \
            (e.get("censored") or {}).get("method") != "tobit":      # a Tobit fit is not re-run as a t-test
        out_s = _outliers(e)
        if out_s:
            vals = {s: v for s, v in e["values"].items() if s not in out_s}
            try:
                r2, _ = stats_mod.compare(vals, e["groups"], e["design"], None, e.get("order") or None,
                                          e.get("transform") or "none")
            except (stats_mod.StatsError, ValueError):
                r2 = {}
            q = _f(r2.get("p")) if r2.get("tested") else None
            if q is not None and (q < ALPHA) != (p < ALPHA):
                reasons.append(f"{', '.join(out_s)} {'is' if len(out_s) == 1 else 'are'} more than 3 MADs from "
                               f"the group median, and without {'it' if len(out_s) == 1 else 'them'} p = {_fmt_p(q)}")
    if not reasons:
        if floored:
            return Finding("stats.assumption_untestable", "info",
                           f"{_label(e)}: {e['test']} gives p = {_fmt_p(p)}, but " + "; ".join(floored)
                           + ". With this few samples the p-value rests on the normality assumption, which they "
                           "cannot check: report the per-sample values and the effect size with its CI next to it.",
                           [_label(e)], {"p": p})
        return None
    return Finding("stats.assumption_sensitive", "warn",
                   f"{_label(e)}: the conclusion depends on the test's assumptions: " + "; ".join(reasons)
                   + ". Report both results and do not rest a claim on the one that is significant.",
                   [_label(e)], {"p": p})


def _perm_min_p(e):
    """The smallest two-sided p an exact permutation test can give at the entry's group sizes (None if unknown)."""
    n = [k for k in (e.get("n") or {}).values() if k]
    if e["design"] == "two_group" and len(n) == 2:
        return min(1.0, 2 / math.comb(n[0] + n[1], n[0]))
    if e["design"] == "paired" and n:
        k = e.get("n_pairs") or min(n)
        return min(1.0, 2 / 2 ** k)
    return None


def _outliers(e):
    out = []
    vals = e["values"]
    if e.get("transform"):          # outliers on the scale the test used
        try:
            vals, _ = stats_mod.transform_values(vals, e["transform"])
        except stats_mod.StatsError:
            return []
    cz = set(((e.get("censored") or {}).get("samples") or {}))    # substituted values are not outliers
    for g in sorted(set(e["groups"].get(s) for s in e["samples"])):
        ss = [s for s in e["samples"] if e["groups"].get(s) == g and s in vals and s not in cz]
        v = np.array([vals[s] for s in ss], float)
        if len(v) < 4:
            continue
        med = np.median(v)
        mad = 1.4826 * np.median(np.abs(v - med))
        if mad <= 0:
            continue
        out += [s for s, x in zip(ss, v) if abs(x - med) / mad > 3]
    return out


def _small_n(ws, e):
    n = [k for k in (e.get("n") or {}).values() if k]
    if not n or not (stats_mod.MIN_REPLICATES <= min(n) <= 5):
        return None
    return Finding("stats.small_n", "info",
                   f"{_label(e)}: {min(n) if min(n) == max(n) else f'{min(n)} to {max(n)}'} samples per group. "
                   "Such a test can detect only large effects: "
                   "report the effect size with its 95% CI and show the individual values; a non-significant result "
                   "is not evidence of no difference.", [_label(e)], {"n": e.get("n")})


def _bounded(ws, e):
    vid = _vid(e)
    low = vid.lower()
    vals = list((e.get("values") or {}).values())
    if not vals or e.get("transform"):     # a test on a log or logit scale chose its scale
        return None
    a = None
    for s in e["samples"]:
        a = ws.store.get(vid.replace("{sample}", clean_id_part(s)))
        if a is not None:
            break
    unit = (a.unit if a is not None else "") or ""
    label = (a.label if a is not None else "") or ""
    text = f"{low} {label.lower()}"
    if low.startswith("qpcr/") and re.search(r"fold|\brq\b|_rq|rel_?expr|relative|2\^|expression", text) \
            and "dct" not in low:
        return Finding("stats.bounded_scale", "warn",
                       f"{_label(e)} tests qPCR fold changes (2^-ddCt) on the fold scale. Fold changes are skewed and "
                       "the control group's values are forced around 1; test the dCt values (qpcr_analyze does), and "
                       "show fold changes only as the back-transformed result.", [_label(e)], {"value_id": vid})
    is_pct = unit in ("%", "pct") or re.search(r"pct|percent|%", text)
    is_frac = (re.search(r"frac|proportion", text) is not None) and all(0 <= v <= 1 for v in vals)
    if is_pct and (min(vals) < 5 or max(vals) > 95) or is_frac and (min(vals) < 0.05 or max(vals) > 0.95):
        return Finding("stats.bounded_scale", "info",
                       f"{_label(e)} compares {'percentages' if is_pct else 'fractions'} with values near the "
                       f"{'0 or 100%' if is_pct else '0 or 1'} bound, where the spread shrinks and the "
                       f"{e['test']} assumptions fail; a logit transform (or a rank-based design) is safer.",
                       [_label(e)], {"value_id": vid, "min": min(vals), "max": max(vals)})
    if e["design"] in PARAMETRIC and re.search(r"fold|ratio|(^|[/_])fc([/_]|$)|relative|normali[sz]ed", text) \
            and min(vals) > 0:
        return Finding("stats.bounded_scale", "info",
                       f"{_label(e)} tests ratios or fold changes on the raw scale, where a halving and a doubling are "
                       "not symmetric; test their logarithm instead.", [_label(e)], {"value_id": vid})
    return None


# ------------------------------------------------------------------ the report's statistics language
SIG_RE = re.compile(r"\b(?<!biologically )(?<!clinically )(?<!physiologically )significant(?:ly)?\b|"
                    r"\bstatistically\s+(?:different|distinct|higher|lower|greater|smaller|increased|decreased|"
                    r"reduced|elevated)", re.I)
DEFINITIONAL_RE = re.compile(r"(considered|deemed|defined as|regarded as|taken as|declared|called)\s+"
                             r"(statistically\s+)?significant|significant\s+(at|if|when)\s+(p|α|alpha|q|fdr)\b", re.I)
EXEMPT_RE = re.compile(r"\bno (statistical )?test\b|\bnot (formally )?tested\b|\buntested\b|\bdescriptive(ly)?\b|"
                       r"\bwithout a (statistical )?test\b|\bnot tested\b|\bno p-?value\b", re.I)
CLAIM_RE = re.compile(r"\b(differ(?:s|ed|ent|ence)?|increase[sd]?|decrease[sd]?|reduced|elevated|higher|lower|greater|"
                      r"smaller|up-?regulated|down-?regulated)\b", re.I)
COMPARE_RE = re.compile(r"\b(than|vs\.?|versus|compared (?:to|with)|relative to|between)\b", re.I)
TREND_RE = re.compile(r"trend(?:ing|ed|s)?\s+towards?\s+(?:statistical\s+)?significance|marginally\s+significant|"
                      r"approach(?:ed|ing|es)?\s+(?:statistical\s+)?significance|borderline\s+significan\w*|"
                      r"near(?:ly)?[\s-]significan\w*|almost\s+significan\w*|tended\s+to(?:wards)?\s+(?:be\s+)?"
                      r"significan\w*|did\s+not\s+quite\s+reach", re.I)
P_ZERO_RE = re.compile(r"\bp\s*(?:-?value)?\s*(?:=|<|≤|<=)\s*0(?:\.0+)?(?![\d.]*[1-9])(?![\w.])", re.I)
P_TYPED_RE = re.compile(r"\bp\s*(?:-?value)?\s*(=|<|≤|<=)\s*(\d*\.?\d+(?:[eE]-?\d+)?)", re.I)
TEST_NAME_RE = re.compile(r"t-test|t test|welch|anova|tukey|mann-whitney|wilcoxon|kruskal|dunn|log-?rank|\bcox\b|"
                          r"mixed(?:-effects)? model|limma|deseq|edger|wald|likelihood ratio|chi-?squared?|χ2|fisher|"
                          r"permutation|holm|benjamini|bonferroni|mantel|friedman|spearman|pearson|regression|gsea|"
                          r"hypergeometric|shapiro|signed-rank|rank-sum", re.I)
NODIFF_RE = re.compile(r"\bno\s+(?:statistically\s+)?(?:significant\s+)?(?:difference|change|effect)\b|"
                       r"\bdid\s+not\s+differ\b|\bnot\s+(?:significantly\s+)?different\b|\bunchanged\b|"
                       r"\bsimilar\s+(?:between|in|across)\b", re.I)
P_LIKE_ID_RE = re.compile(r"(^|/)(p|p_adj|padj|p_holm|p_bh|pvalue|p_value|fdr|q|qvalue|rank_p|permutation_p|"
                          r"subject_means_p)$")
ABBR_RE = re.compile(r"\b(vs|e\.g|i\.e|approx|Fig|Figs|cf|al|resp|ca|n\.s)\.", re.I)
LINT_REFUSALS = 1
CORRECTION_RE = re.compile(r"holm|bonferroni|benjamini|\bBH\b|\bFDR\b|false discovery|adjusted|q-value|p_holm|p_bh|"
                           r"p_adj|stats/session/|multiple (?:comparisons?|testing|tests|hypothes)|tukey|dunn|"
                           r"family-?wise", re.I)
MAX_DIFF_NOTES = 5


def _units(text):
    """(paragraph index, sentence) for every sentence; list items, table rows and headings are their own paragraph."""
    from .report import CITE_RE
    out, para, buf = [], 0, []

    def flush():
        nonlocal para, buf
        if buf:
            chunk = " ".join(buf)
            # keep citations whole and abbreviations from ending a sentence
            prot = CITE_RE.sub(lambda m: m.group(0).replace(". ", ".\u2060"), chunk)
            prot = ABBR_RE.sub(lambda m: m.group(0)[:-1] + "\u2024", prot)
            for snt in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[(*_\"'])", prot):
                snt = snt.replace("\u2024", ".").replace("\u2060", "").strip()
                if snt:
                    out.append((para, snt))
            para += 1
            buf = []
    for line in str(text or "").splitlines():
        s = line.strip()
        if not s:
            flush()
            continue
        if s.startswith("#"):
            flush()
            continue
        if re.match(r"^(\||[-*+]\s|\d+[.)]\s)", s):
            flush()
            buf = [s]
            flush()
            continue
        buf.append(s)
    flush()
    return out


def _test_context(ws):
    """IDs and tools of the stored test results, for deciding whether a sentence cites a test."""
    tools = {e["tool"] for e in tests(ws) if e.get("tool")}
    p_values = []
    for aid, a in ws.store.items.items():
        if a.kind == "number" and (P_LIKE_ID_RE.search(aid) or _is_p_id(aid)):
            if (a.provenance or {}).get("tool"):
                tools.add(a.provenance["tool"])
            if _f(a.value) is not None:
                p_values.append(a.value)
    return tools, p_values


def _cites_test(sentence, ws, tools):
    from .report import CITE_RE
    for m in CITE_RE.finditer(sentence):
        aid = m.group(1).strip()
        a = ws.store.get(aid)
        if a is None:
            continue
        if aid.startswith("stats/") or P_LIKE_ID_RE.search(aid) or _is_p_id(aid):
            return True
        lab = (a.label or "").lower()
        if "p-value" in lab or "fdr" in lab or re.search(r"\bp\b", lab):
            return True
        if (a.provenance or {}).get("tool") in tools:
            return True
    return False


def _typed_p_supported(sentence, p_values):
    for m in P_TYPED_RE.finditer(sentence):
        op, txt = m.group(1), m.group(2)
        try:
            v = float(txt)
        except ValueError:
            continue
        if op == "=":
            dec = len(txt.split(".")[1]) if "." in txt and "e" not in txt.lower() else 0
            tol = 0.5 * 10 ** (-dec) + 1e-12 if dec else abs(v) * 0.05
            if any(abs(pv - v) <= tol for pv in p_values):
                return True
        elif v not in (0.05, 0.1) and any(pv < v for pv in p_values):
            return True
    return False


def _snip(s, n=140):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " ..."


def lint_report(report, ws):
    """{"hard": [...], "notes": [...]}: each item {"rule", "text", "sentence"}. Hard items refuse finish once."""
    from .report import CITE_RE, render
    hard, notes = [], []
    units = _units(report)
    tools, p_values = _test_context(ws)
    cites = [_cites_test(s, ws, tools) or _typed_p_supported(s, p_values) for _, s in units]
    by_name = {e["name"]: e for e in tests(ws) if e["tool"] == "compare_groups" and e.get("tested")}

    def supported(i):
        para = units[i][0]
        return any(cites[j] for j in (i - 1, i, i + 1) if 0 <= j < len(units) and units[j][0] == para)
    for i, (_, s) in enumerate(units):
        bare = CITE_RE.sub(" ", s)
        if TREND_RE.search(bare):
            notes.append({"rule": "trend_language", "sentence": _snip(s),
                          "text": f"\"{_snip(s, 90)}\": 'trend toward significance' or 'marginally significant' "
                                  "describes a non-significant result as if it were nearly an effect; report the "
                                  "estimate with its CI instead."})
        exempt = EXEMPT_RE.search(bare) is not None
        if SIG_RE.search(bare) and not DEFINITIONAL_RE.search(bare) and not exempt and not supported(i):
            hard.append({"rule": "significance_without_test", "sentence": _snip(s),
                         "text": f"\"{_snip(s, 90)}\" claims statistical significance but no test result is cited "
                                 "in or next to it; cite the test's p-value artifact (e.g. [[stats/<name>/p]]) or "
                                 "remove the word 'significant'."})
        elif CLAIM_RE.search(bare) and COMPARE_RE.search(bare) and not SIG_RE.search(bare) and not exempt \
                and not supported(i) and not NODIFF_RE.search(bare):
            notes.append({"rule": "difference_without_test", "sentence": _snip(s),
                          "text": f"\"{_snip(s, 90)}\" states a difference between groups without a test result "
                                  "next to it; it is a description of the values, not a tested difference."})
        if NODIFF_RE.search(bare) and "evidence" not in bare.lower():
            for m in CITE_RE.finditer(s):
                aid = m.group(1).strip()
                if not aid.startswith("stats/"):
                    continue
                e = by_name.get(aid.split("/")[1]) or next(
                    (x for x in by_name.values() if clean_id_part(x["name"]) == aid.split("/")[1]), None)
                if e and e["p"] >= ALPHA and e.get("n") and min(e["n"].values()) < 6:
                    notes.append({"rule": "no_difference_small_n", "sentence": _snip(s),
                                  "text": f"\"{_snip(s, 90)}\": a non-significant test with {min(e['n'].values())} "
                                          "samples per group does not show there is no difference (absence of "
                                          "evidence); give the effect size with its 95% CI and the differences it "
                                          "cannot exclude."})
                    break
    diff = [n for n in notes if n["rule"] == "difference_without_test"]
    if len(diff) > MAX_DIFF_NOTES:
        notes = [n for n in notes if n["rule"] != "difference_without_test"] + diff[:MAX_DIFF_NOTES] + [
            {"rule": "difference_without_test", "sentence": "",
             "text": f"... and {len(diff) - MAX_DIFF_NOTES} more sentences that state a group difference without a "
                     "test result next to them."}]
    rendered, _ = render(report, ws.store)
    for m in P_ZERO_RE.finditer(rendered):
        hard.append({"rule": "p_zero", "sentence": _snip(rendered[max(0, m.start() - 40): m.end() + 20]),
                     "text": f"\"{m.group(0)}\": a p-value is never exactly 0; write p < 0.001 (or the stored value "
                             "in scientific notation)."})
    has_p = bool(P_TYPED_RE.search(rendered)) or any(
        P_LIKE_ID_RE.search(m.group(1).strip()) for m in CITE_RE.finditer(report))
    if has_p and not TEST_NAME_RE.search(rendered):
        notes.append({"rule": "test_not_named", "sentence": "",
                      "text": "The report gives p-values but never names the test that produced them; name each "
                              "test (and the correction for multiple tests, if any)."})
    try:                                   # significance claimed against the p the sentence cites (integrity_checks)
        from .integrity_checks import significance_claims
        hard += significance_claims(report, ws)
    except Exception:  # noqa: BLE001
        pass
    return {"hard": hard, "notes": notes}


def finish_check(ws, report):
    """(problem or None, notes section). The hard items refuse finish once; after that, and for the other items,
    they are listed in a "Statistics notes" section of the report."""
    try:
        lint = lint_report(report, ws)
    except Exception:  # noqa: BLE001 - a lint failure must not lose the report
        return None, ""
    try:
        item = _multiplicity_item(ws, report)
    except Exception:  # noqa: BLE001
        item = None
    if item:
        lint["hard"].append(item)
    ws.stats_lint = lint
    refused = getattr(ws, "stats_lint_refusals", 0)
    if lint["hard"] and refused < LINT_REFUSALS:
        ws.stats_lint_refusals = refused + 1
        return ("the report's statistics need fixing: " + " ".join(f"({i}) {h['text']}" for i, h in
                                                                   enumerate(lint["hard"], 1)), "")
    items = lint["hard"] + lint["notes"]
    if not items and not tests(ws):
        return None, ""
    lines = ["", "## Statistics notes", ""]
    lines += [f"- {it['text']}" for it in items]
    if tests(ws):
        lines.append("- Every hypothesis test run in this analysis is listed in stats_tests.json with its design, "
                     "samples, the samples excluded at the time and its p-value.")
    return None, "\n".join(lines) + "\n"


def register():
    from .verifier import VERIFY_HOOKS
    if audit not in VERIFY_HOOKS:
        VERIFY_HOOKS.append(audit)


register()
