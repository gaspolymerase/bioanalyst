"""Agent tool: observed category counts against expected ratios (genotypes against Mendelian ratios, sex ratios,
phenotype classes). The statistics live in ratio_test.py.

Counts must come from the data, never be typed from memory: stored artifacts ([[id]]), a column of a data file or of a
stored table (one row per animal, or with a count column), or stored per-sample texts (e.g. gel genotype calls).
A typed count is accepted only when the experiment sheet writes that number.
"""

import fnmatch
import math
import re

import pandas as pd

from .artifacts import clean_id_part
from .ratio_test import RatioError, ratio_test as _test
from .tools import ToolError, tool
from .study_replay import recorded  # each call kept in the recipe, replayed by reproduce.py

SOURCE_KEYS = ("file", "table", "artifacts")


def _norm(v):
    return str(v).strip()


def _from_source(ws, spec, expected):
    """Counts {category: n} from a data file column, a stored table column or stored per-sample values."""
    col, cnt = spec.get("column"), spec.get("count_column")
    if spec.get("artifacts"):
        pat = str(spec["artifacts"]).replace("{sample}", "*")
        vals = [a.value for aid, a in ws.store.items.items() if fnmatch.fnmatchcase(aid, pat)
                and a.kind in ("text", "number") and a.value not in (None, "")]
        if not vals:
            raise ToolError(f"no stored values match {spec['artifacts']!r}")
        series, weights, src = pd.Series([_norm(v) for v in vals]), None, f"stored values {spec['artifacts']}"
    else:
        if not col:
            raise ToolError("name the column that holds the categories (column=...)")
        if spec.get("file"):
            from .tabular import dataframe
            df = dataframe(ws.data_path(spec["file"]))
            src = f"{spec['file']} column {col}"
        else:
            aid = str(spec["table"]).strip().strip("[]").strip()
            a = ws.store.get(aid)
            if a is None or a.kind != "table" or not a.path:
                raise ToolError(f"no stored table {aid!r}")
            from pathlib import Path
            df = pd.read_csv(Path(ws.store.run_dir) / a.path, dtype=str)
            src = f"stored table {aid} column {col}"
        lower = {str(c).strip().lower(): c for c in df.columns}
        for c in [col] + ([cnt] if cnt else []):
            if str(c).strip().lower() not in lower:
                raise ToolError(f"no column {c!r}; columns are {list(df.columns)}")
        series = df[lower[str(col).strip().lower()]].map(_norm)
        weights = None
        if cnt:
            weights = pd.to_numeric(df[lower[str(cnt).strip().lower()]], errors="coerce")
            if weights.isna().any() or (weights < 0).any() or ((weights % 1) != 0).any():
                raise ToolError(f"the count column {cnt!r} must hold whole numbers >= 0")
    keep = ~series.isin(["", "nan", "None", "NA"])
    series = series[keep]
    weights = weights[keep] if weights is not None else None
    mapping = spec.get("map") or {}
    if mapping:
        series = series.map(lambda v: _norm(mapping.get(v, v)))
    cats = spec.get("categories") or (list(expected) if isinstance(expected, dict) else None)
    levels = list(dict.fromkeys(series))
    if cats is None:
        if isinstance(expected, (str, list, tuple)):
            raise ToolError(f"the categories found are {levels}: give their order with categories=[...] (to match "
                            f"the expected ratio {expected!r}) or expected as {{category: weight}}")
        cats = levels
    cats = [_norm(c) for c in cats]
    other = sorted(set(levels) - set(cats))
    if other:
        raise ToolError(f"values {other} are not among the categories {cats}; map them (map={{value: category}}) "
                        "or list them")
    counts = {}
    for c in cats:
        m = series == c
        counts[c] = int(weights[m].sum()) if weights is not None else int(m.sum())
    return counts, src


def _resolve(ws, counts, expected):
    """({category: count}, {category: source}, description) from the counts argument."""
    if isinstance(counts, dict) and any(k in counts for k in SOURCE_KEYS):
        c, src = _from_source(ws, counts, expected)
        return c, {k: src for k in c}, src
    if not isinstance(counts, dict) or not counts:
        raise ToolError("counts is {category: [[artifact_id]]} or a source: {\"file\": ..., \"column\": ...}, "
                        "{\"table\": <stored table>, \"column\": ...} or {\"artifacts\": \"gel/sample/*/genotype\"}")
    from .colkinds import number_in_sheet
    out, srcs, typed, missing = {}, {}, [], []
    for cat, v in counts.items():
        s = str(v).strip()
        m = re.fullmatch(r"\[\[([^\]]+)\]\]", s)
        aid = m.group(1).strip() if m else (s if "/" in s else None)
        if aid:
            a = ws.store.get(aid)
            if a is None or a.kind != "number":
                missing.append(aid)
                continue
            out[str(cat)], srcs[str(cat)] = a.value, aid
            continue
        if isinstance(v, bool):
            typed.append(f"{cat}={v}")
            continue
        try:
            f = float(s)
        except ValueError:
            typed.append(f"{cat}={v}")
            continue
        if not math.isfinite(f) or not number_in_sheet(getattr(ws, "sheet_text", "") or "", s):
            typed.append(f"{cat}={v}")
            continue
        out[str(cat)], srcs[str(cat)] = f, "experiment sheet"
    if missing:
        raise ToolError(f"no stored number for {sorted(set(missing))[:8]}; list_artifacts shows the IDs")
    if typed:
        raise ToolError(f"counts must come from the data, not be typed: {typed[:6]} are neither stored results nor "
                        "numbers the experiment sheet writes. Cite stored counts as [[artifact_id]] or read them from "
                        "a table: {\"file\": \"pups.csv\", \"column\": \"genotype\"}")
    return out, srcs, ", ".join(dict.fromkeys(srcs.values()))


@tool("Test observed category counts against expected ratios, e.g. genotypes of a heterozygous cross against "
      "Mendelian 1:2:1, a backcross 1:1, a sex ratio, phenotype classes 9:3:3:1. Chi-square goodness of fit when every "
      "expected count is at least 5, otherwise the exact multinomial test (exact binomial for two categories); per "
      "category the observed and expected proportion, a Wilson 95% CI and Goodman simultaneous 95% CIs, and the "
      "adjusted residual (which category departs). Counts must come from the data: {category: \"[[artifact_id]]\"}, "
      "a data file or stored table column ({\"file\": \"pups.csv\", \"column\": \"genotype\"}, optional "
      "count_column, map {value: category}, categories [order]) or stored per-sample values ({\"artifacts\": "
      "\"gel/sample/*/genotype\"}); a typed count is accepted only when the sheet writes it. Categories with no "
      "animals must be listed (expected as {category: weight} lists them). A non-significant result with few animals "
      "does not show the ratio is as expected. Stored as stats/ratio/<name>/p (test, n, chisq, df), "
      "stats/ratio/<name>/cat/<category>/observed (expected, observed_prop, ci_low, ci_high, simul_ci_low, "
      "simul_ci_high, expected_prop, adj_residual) and the table stats/ratio/<name>/table.",
      {"name": {"type": "string", "description": "a short name for the test, e.g. 'pups_genotype'"},
       "counts": {"type": "object", "description": "{category: \"[[artifact_id]]\"} or a source: {\"file\" | "
                                                    "\"table\": ..., \"column\": ..., \"count_column\": ..., "
                                                    "\"map\": {...}, \"categories\": [...]} or {\"artifacts\": "
                                                    "\"<id pattern>\"}"},
       "expected": {"description": "expected ratio: \"1:2:1\" in the categories' order, a list, or {category: "
                                   "weight}"},
       "method": {"type": "string", "enum": ["auto", "chisq", "exact"],
                  "description": "auto (default): chi-square when every expected count >= 5, else exact"}},
      ["name", "counts", "expected"])
@recorded
def ratio_test(ws, name, counts, expected, method="auto"):
    if isinstance(counts, str) and counts.strip().startswith("{"):
        import json
        counts = json.loads(counts)
    if isinstance(expected, str) and expected.strip().startswith(("{", "[")):
        import json
        expected = json.loads(expected)
    vals, srcs, desc = _resolve(ws, counts, expected)
    try:
        res = _test(vals, expected, method=method)
    except RatioError as e:
        raise ToolError(str(e)) from None
    base = f"stats/ratio/{clean_id_part(name)}"
    prov = {"tool": "ratio_test", "source": desc, "expected": expected, "method": res["method"],
            "samples": res["categories"]}
    st = ws.store
    st.number(f"{base}/p", res["p"], "", f"p-value ({res['test']})", prov)
    st.number(f"{base}/n", res["n"], "", "total count", prov)
    st.number(f"{base}/min_expected", res["min_expected"], "", "smallest expected count", prov)
    if "chisq" in res:
        st.number(f"{base}/chisq", res["chisq"], "", "chi-square statistic", prov)
        st.number(f"{base}/df", res["df"], "", "degrees of freedom", prov)
    st.text(f"{base}/test", res["test"], "statistical test", prov)
    for r in res["rows"]:
        cid = f"{base}/cat/{clean_id_part(r['category'])}"
        for k in ("observed", "expected", "observed_prop", "expected_prop", "ci_low", "ci_high", "simul_ci_low",
                  "simul_ci_high", "adj_residual"):
            v = r[k]
            if v is not None and math.isfinite(float(v)):
                st.number(f"{cid}/{k}", float(v), "", f"{k.replace('_', ' ')} ({r['category']})",
                          {**prov, "count_source": srcs.get(r["category"])})
    st.table(f"{base}/table", pd.DataFrame(res["rows"]), f"observed vs expected ({name})", prov)
    dev = [r["category"] for r in res["rows"] if abs(r["adj_residual"]) >= 1.96]
    out = {"test": res["test"], "n": res["n"], "p": res["p"], "counts_from": desc,
           "categories": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in res["rows"]],
           "artifact_prefix": base + "/",
           "note": ("p < 0.05: the counts depart from the expected ratio" + (f" (most in {', '.join(dev)})" if dev
                                                                            else "") if res["p"] < 0.05 else
                    f"p >= 0.05: no departure detected with n = {res['n']}; this does not show the ratio is as "
                    "expected (report the proportions with their CIs)")}
    for k in ("chisq", "df", "warning"):
        if k in res:
            out[k] = res[k]
    if res["small_expected"] and res["method"] == "exact":
        out["why_exact"] = (f"expected counts below 5 for {', '.join(res['small_expected'])}: the exact test is used "
                            "instead of chi-square")
    return out
