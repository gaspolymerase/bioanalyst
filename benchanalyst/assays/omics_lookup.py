"""Named genes or proteins in a stored DE result: the row for each, or why it has none.

`bulk_lookup` / `prot_lookup` answer "what happened to gene X" without a custom step: the stored DE result (log2FC,
95% CI, p, FDR, mean expression) for each named gene or protein, matched by symbol, Ensembl or UniProt ID, a gene name
of a protein group, or an alias / previous symbol (HGNC, human; the bundled gene_aliases_hgnc.tsv.gz; mouse and rat
symbols match case-insensitively). A name that is in the data but has no test result says why:

- bulk RNA-seq: removed by the expression filter (filterByExpr: CPM over the cut-off in n of the needed samples,
  total reads), not expressed (no filter run), not measured in its count batch, or tested without an FDR
  (independent filtering);
- proteomics: removed by prot_filter (contaminant, decoy, only identified by site, too few valid values per group,
  single peptide) or kept but not tested (fewer than min_obs observed values in a compared group).

    find(query, names_by_row) -> [(row, matched_by)]
    bulk_rows(sess, queries, de=None) -> DataFrame
    prot_rows(sess, queries, de=None) -> DataFrame
"""

import gzip
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ALIAS_FILE = Path(__file__).with_name("gene_aliases_hgnc.tsv.gz")
UNIPROT = re.compile(r"^([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-\d+)?$")
ENS_VERSION = re.compile(r"^(ENS[A-Z]*[GTP]\d{6,})\.\d+$", re.IGNORECASE)


def _norm(x):
    s = str(x).strip()
    m = ENS_VERSION.match(s)
    return (m.group(1) if m else s).upper()


@lru_cache(maxsize=1)
def hgnc():
    """({NAME: {official symbols}}, {official: {"ids": {symbol, Ensembl, UniProt}, "old": {previous symbols and
    aliases}}}) from the bundled HGNC table (upper case)."""
    by_name, names_of = {}, {}
    try:
        with gzip.open(ALIAS_FILE, "rt") as f:
            t = pd.read_csv(f, sep="\t", comment="#", dtype=str).fillna("")
    except OSError:
        return by_name, names_of
    for sym, ens, ali, prev, uni in t[["symbol", "ensembl", "aliases", "previous", "uniprot"]].itertuples(index=False):
        ids = {_norm(n) for n in {sym, ens} | set(uni.split(",")) if n}
        old = {_norm(n) for n in set(prev.split(",")) | set(ali.split(",")) if n}
        names_of[sym.upper()] = {"ids": ids, "old": old - ids}
        for n in ids | old:
            by_name.setdefault(n, set()).add(sym.upper())
    return by_name, names_of


def _index(names_by_row):
    idx = {}
    for i, names in enumerate(names_by_row):
        for kind, n in names:
            if n:
                idx.setdefault(_norm(n), []).append((i, kind))
    return idx


def find(query, idx):
    """Rows matching a query: by an ID or name the table carries, else through HGNC (alias, previous symbol, the
    official symbol's IDs). Returns [(row, matched_by)]."""
    q = _norm(query)
    if not q:
        return []
    direct = idx.get(q, [])
    if not direct and "-" in q and UNIPROT.match(q):                 # an isoform accession: the canonical entry
        direct = [(i, k + " (canonical of the isoform)") for i, k in idx.get(q.split("-")[0], [])]
    if direct:
        seen, out = set(), []
        for i, k in direct:
            if i not in seen:
                seen.add(i)
                out.append((i, k))
        return out
    by_name, names_of = hgnc()
    # the official symbol a name stands for: itself when it is one (PER1 is PER1, not PGAP3 whose alias it is)
    cands = [q] if q in names_of else sorted(by_name.get(q, ()))
    out, seen = [], set()
    for sym in cands:
        ent = names_of.get(sym, {"ids": set(), "old": set()})
        tiers = [sorted(ent["ids"]),
                 # an old symbol or alias in the table, unless it is another gene's current symbol
                 sorted(n for n in ent["old"] if n not in names_of)]
        for names in tiers:
            got = []
            for n in names:
                for i, k in idx.get(n, []):
                    if i not in seen:
                        seen.add(i)
                        got.append((i, f"HGNC: {query} = {sym}" + ("" if n == sym else f" ({k} {n})")))
            if got:
                out += got
                break
    return out


def _queries(q):
    if isinstance(q, str):
        q = [x for x in re.split(r"[,;\n]+", q)]
    return [str(x).strip() for x in (q or []) if str(x).strip()]


def _f(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return np.nan
    return v


# ====================================================================== bulk RNA-seq
def _bulk_filter_stats(sess):
    """Per gene of the counts: CPM samples over the filter's cut-off, the samples needed, total reads, and the reason
    text of a removed gene ({gene: dict}); recomputed from the last bulk_filter call."""
    from . import omics_de as ode
    C = sess.counts
    op = next((o for o in reversed(sess.ops) if o["op"] == "filter"), None)
    if op is None or sess.filter_info is None:
        return None
    use = list(sess.filter_info.get("samples") or [])
    gf = op.get("group_field")
    info = sess._sample_info(op.get("conditions")) if gf else None
    bg = sess.batch_groups() or {None: use}
    out = {}
    for b, smp in bg.items():
        ub = [x for x in use if x in set(smp)]
        if not ub:
            continue
        present = C[ub].notna().all(axis=1)
        X = C.loc[present, ub]
        grp = [info.at[x, gf] for x in ub] if gf else None
        _, fi = ode.filter_by_expr(X.to_numpy(float), group=grp, min_count=op.get("min_count", 10),
                                   min_total_count=op.get("min_total_count", 15))
        lib = X.sum(axis=0).to_numpy(float)
        cpm = X.to_numpy(float) / lib * 1e6
        above = (cpm >= fi["cpm_cutoff"]).sum(axis=1)
        tot = X.sum(axis=1).to_numpy(float)
        for g, a, t, m in zip(X.index, above, tot, cpm.mean(axis=1)):
            out[g] = {"count_batch": b, "cpm_cutoff": fi["cpm_cutoff"], "samples_above_cutoff": int(a),
                      "samples_needed": fi["min_samples"], "filter_samples": len(ub), "total_reads": float(t),
                      "min_total_count": fi["min_total_count"], "mean_cpm": float(m)}
    return out


def bulk_rows(sess, queries, de=None):
    """One row per (query, matching gene, DE result)."""
    C = sess.counts
    if C is None:
        raise ValueError("call bulk_load first")
    qs = _queries(queries)
    if not qs:
        raise ValueError("name at least one gene (symbol, Ensembl ID or alias)")
    genes = list(C.index)
    syms = [sess.symbol(g) for g in genes]
    idx = _index([[("ID", g), ("symbol", s)] for g, s in zip(genes, syms)])
    tested = {k: r for k, r in sess.de_runs.items() if r.get("tested")}
    if not tested:
        raise ValueError("no tested DE result; run bulk_de first")
    if de is None or str(de).strip().lower() == "all":
        keys = list(tested)
    else:
        want = str(de).strip().lower()
        keys = [k for k in tested if k.lower() in (want, want.replace(" ", "_"))]
        if not keys:
            raise ValueError(f"no DE result {de!r}; results: {list(tested)}")
    fstats = _bulk_filter_stats(sess) or {}
    lib_all = C.sum(axis=0)
    sym_count = pd.Series(syms).str.upper().value_counts()
    rows = []
    for q in qs:
        hits = find(q, idx)
        if not hits:
            rows.append({"query": q, "matched_by": "", "feature": "", "symbol": "", "contrast": "",
                         "status": "not found", "reason": "no gene of the count table has this ID, symbol or alias"})
            continue
        for i, how in hits:
            g, sym = genes[i], syms[i]
            if len(hits) > 1:
                how = f"{how}; one of {len(hits)} rows matching {q}"
            fs = fstats.get(g, {})
            for k in keys:
                r = tested[k]
                t = r["table"]
                smp = [s for s in r.get("samples") or [] if s in C.columns]
                row = {"query": q, "matched_by": how, "feature": str(g), "symbol": sym,
                       "contrast": f"{r['b']}_vs_{r['a']}", "de": k}
                if r.get("batch") is not None:
                    row["count_batch"] = r["batch"]
                lib = lib_all[smp] if smp else lib_all
                vals = C.loc[g, smp] if smp else C.loc[g]
                row["mean_cpm"] = float((vals / lib * 1e6).mean()) if vals.notna().all() else np.nan
                hit = t.index[t["feature"].astype(str) == str(g)]
                if len(hit):
                    tr = t.loc[hit[0]]
                    p, q_ = _f(tr.get("p")), _f(tr.get("fdr"))
                    row.update({k2: _f(tr.get(k2)) for k2 in ("log2fc", "ci_low", "ci_high")})
                    row.update({"p": p, "fdr": q_, "ave_expr": _f(tr.get("ave_expr"))})
                    if np.isnan(p):
                        row["status"], row["reason"] = "not tested", "in the model, but no p-value (the fit failed)"
                    elif np.isnan(q_):
                        row["status"] = "tested"
                        row["reason"] = ("p-value computed; no FDR: below the independent-filtering threshold of the "
                                         "NB GLM (its adjusted p is NA, as in DESeq2)")
                    else:
                        row["status"], row["reason"] = "tested", ""
                    if bool(tr.get("zero_group", False)):
                        row["reason"] = (row["reason"] + "; " if row["reason"] else "") + \
                            "a compared group has only zeros: log2FC with edgeR's prior count, no CI"
                elif r.get("batch") is not None and C.loc[g, smp].isna().any():
                    row["status"] = "not measured"
                    row["reason"] = f"not in the count files of count batch {r['batch']} (a different gene set)"
                elif fs and (sess.keep is not None and not bool(sess.keep.get(g, True))
                             or (r.get("batch") in sess.keep_by_batch and not bool(sess.keep_by_batch[r["batch"]].get(g)))):
                    row["status"] = "filtered"
                    row["reason"] = (f"removed by the expression filter (edgeR filterByExpr): CPM >= "
                                     f"{fs['cpm_cutoff']:.3g} in {fs['samples_above_cutoff']} of {fs['filter_samples']} "
                                     f"samples (needs {fs['samples_needed']:g}) and {fs['total_reads']:g} reads in "
                                     f"total (needs {fs['min_total_count']:g})")
                elif sess.keep is None:
                    row["status"] = "filtered"
                    row["reason"] = ("not expressed: CPM >= 1 in fewer than 2 samples (no bulk_filter was run, so "
                                     "bulk_de kept genes by this rule)")
                else:
                    row["status"], row["reason"] = "not tested", "not in the DE result's genes"
                if fs:
                    row.update({"samples_above_cutoff": fs["samples_above_cutoff"],
                                "samples_needed": fs["samples_needed"], "total_reads": fs["total_reads"]})
                row["_part"] = sym if sym_count.get(str(sym).upper(), 0) == 1 else str(g)
                rows.append(row)
    return _order(pd.DataFrame(rows), ("query", "matched_by", "feature", "symbol", "count_batch", "contrast", "de",
                                       "status", "reason", "log2fc", "ci_low", "ci_high", "p", "fdr", "ave_expr",
                                       "mean_cpm", "samples_above_cutoff", "samples_needed", "total_reads"))


def _order(df, cols):
    have = [c for c in cols if c in df.columns]
    return df[have + [c for c in df.columns if c not in have]]


# ====================================================================== proteomics
def _accessions(text):
    out = []
    for part in re.split(r"[;,\s]+", str(text or "")):
        for tok in part.split("|"):
            tok = tok.strip()
            if tok:
                out.append(tok)
    return out


def _prot_filter_reasons(sess):
    """{annotation row: reason} for groups prot_filter removed (recomputed from the last filter call)."""
    op = next((o for o in reversed(sess.ops) if o["op"] == "filter"), None)
    if op is None or sess.keep is None:
        return {}
    X, ann = sess.raw, sess.annot
    out = {}
    use = [s for s in X.columns if s not in set(op.get("excluded") or ())]
    valid = X[use].notna()
    mv = op.get("min_valid", 2)
    per = None
    if op.get("group_field"):
        info = sess._sample_info(op.get("conditions"))
        gf = op["group_field"]
        groups = {s: info.at[s, gf] for s in use if s in info.index and gf in info.columns
                  and isinstance(info.at[s, gf], str)}
        per = pd.DataFrame({g: valid[[s for s in groups if groups[s] == g]].sum(axis=1)
                            for g in sorted(set(groups.values()))})
    for i in ann.index[~sess.keep.to_numpy()]:
        why = []
        for flag, col, txt in (("contaminants", "contaminant", "a contaminant"), ("decoys", "decoy", "a decoy"),
                               ("only_by_site", "only_by_site", "only identified by site")):
            if op.get(flag, True) and bool(ann.at[i, col]):
                why.append(txt)
        if not why:
            mode = op.get("min_valid_mode", "any_group") if per is not None else "total"
            if per is not None:
                ok = bool((per.loc[i] >= mv).any() if mode == "any_group" else
                          ((per.loc[i] >= mv).all() if mode == "all_groups" else valid.loc[i].sum() >= mv))
                counts = ", ".join(f"{g} {int(per.at[i, g])}" for g in per.columns)
            else:
                ok = bool(valid.loc[i].sum() >= mv)
                counts = str(int(valid.loc[i].sum()))
            need = {"any_group": "in at least one group", "all_groups": "in every group", "total": "in total"}[mode]
            if ok and op.get("single_peptide") == "filter" and ann.at[i, "peptides"] == 1:
                why.append("identified by one peptide (single_peptide='filter')")
            else:
                why.append(f"too few valid values ({counts}; needs {mv} {need})")
        out[i] = "removed by prot_filter: " + "; ".join(why)
    return out


def prot_rows(sess, queries, de=None):
    ann = sess.annot
    if ann is None:
        raise ValueError("call prot_load first")
    qs = _queries(queries)
    if not qs:
        raise ValueError("name at least one protein (gene name, UniProt accession or alias)")
    names = []
    for i in ann.index:
        n = [("protein ID", a) for a in _accessions(ann.at[i, "protein_ids"])]
        n += [("protein ID", a) for a in _accessions(ann.at[i, "all_protein_ids"])] if "all_protein_ids" in ann else []
        n += [("gene name", g) for g in str(ann.at[i, "genes"] or "").split(";")]
        n += [("label", ann.at[i, "label"])]
        if "names" in ann.columns and isinstance(ann.at[i, "names"], str):
            n += [("entry name", x) for x in _accessions(ann.at[i, "names"])]
        names.append(n)
    idx = _index(names)
    tested = {k: r for k, r in sess.de_runs.items() if r.get("tested")}
    if not tested:
        raise ValueError("no tested result; run prot_de first")
    if de is None or str(de).strip().lower() == "all":
        keys = list(tested)
    else:
        want = str(de).strip().lower()
        keys = [k for k in tested if k.lower() in (want, want.replace(" ", "_"))]
        if not keys:
            raise ValueError(f"no DE result {de!r}; results: {list(tested)}")
    reasons = _prot_filter_reasons(sess)
    min_obs = next((o.get("min_obs", 2) for o in reversed(sess.ops) if o["op"] == "de"), 2)
    lab_count = ann["label"].astype(str).str.upper().value_counts()
    rows = []
    for q in qs:
        hits = find(q, idx)
        if not hits:
            rows.append({"query": q, "matched_by": "", "feature": "", "label": "", "contrast": "",
                         "status": "not found", "reason": "no protein group of the table has this ID, gene name or "
                                                          "alias"})
            continue
        for i, how in hits:
            if len(hits) > 1:
                how = f"{how}; one of {len(hits)} groups matching {q}"
            feat, lab = str(ann.at[i, "protein_ids"]), str(ann.at[i, "label"])
            raw = sess.raw.loc[i]
            for k in keys:
                r = tested[k]
                t = r["table"]
                row = {"query": q, "matched_by": how, "feature": feat, "label": lab, "genes": ann.at[i, "genes"],
                       "contrast": f"{r['b']}_vs_{r['a']}", "de": k}
                smp = [s for s in r.get("samples") or [] if s in sess.raw.columns]
                hit = t.index[t["feature"].astype(str) == feat]
                if len(hit):
                    tr = t.loc[hit[0]]
                    row.update({c: _f(tr.get(c)) for c in ("log2fc", "ci_low", "ci_high", "p", "fdr", "ave_expr")})
                    nb, na = tr.get(f"n_obs_{r['b']}"), tr.get(f"n_obs_{r['a']}")
                    row["n_obs_b"], row["n_obs_a"] = _f(nb), _f(na)
                    if np.isnan(row["p"]):
                        row["status"] = "not tested"
                        row["reason"] = (f"too few observed values: {int(_f(nb))} in {r['b']}, {int(_f(na))} in "
                                         f"{r['a']} (needs {min_obs} in each compared group; no imputation)")
                    else:
                        row["status"], row["reason"] = "tested", ""
                        if "depends_on_imputation" in tr and bool(tr.get("depends_on_imputation")):
                            row["reason"] = "significant only with imputed values"
                elif i in reasons:
                    row["status"], row["reason"] = "filtered", reasons[i]
                    gr = r.get("groups") or {}
                    row["n_obs_b"] = float(sum(1 for s in smp if gr.get(s) == r["b"] and pd.notna(raw[s])))
                    row["n_obs_a"] = float(sum(1 for s in smp if gr.get(s) == r["a"] and pd.notna(raw[s])))
                else:
                    row["status"], row["reason"] = "not tested", "not among the groups prot_de tested"
                lv = np.log2(pd.to_numeric(raw[smp] if smp else raw, errors="coerce").astype(float))
                if sess.process_info and sess.process_info.get("already_log"):
                    lv = pd.to_numeric(raw[smp] if smp else raw, errors="coerce").astype(float)
                lv = lv[np.isfinite(lv)]
                row["mean_log2_raw"] = float(lv.mean()) if len(lv) else np.nan
                row["_part"] = lab if lab_count.get(lab.upper(), 0) == 1 else feat
                rows.append(row)
    return _order(pd.DataFrame(rows), ("query", "matched_by", "feature", "label", "genes", "contrast", "de", "status",
                                       "reason", "log2fc", "ci_low", "ci_high", "p", "fdr", "ave_expr", "n_obs_b",
                                       "n_obs_a", "mean_log2_raw"))


# ====================================================================== storing and returning
def store_lookup(store, prefix, df, name, tool, with_batched=None):
    """Store a lookup: each tested row's numbers as <prefix>/de/<result>/<gene>/log2fc|ci_low|ci_high|p|fdr|ave_expr,
    its status as .../status, and the whole table as <prefix>/lookup/<name>. Returns the tool result (the table rides
    along under "_table" for the writer; the tool removes it)."""
    from ..artifacts import clean_id_part
    name = clean_id_part(name or "_".join(dict.fromkeys(df["query"].astype(str)))[:60])
    prov = {"tool": tool}
    tab = df.drop(columns=["_part"], errors="ignore")
    rows = []
    import contextlib
    with (with_batched(store) if with_batched else contextlib.nullcontext()):
        for r in df.to_dict("records"):
            out = {k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in r.items()
                   if k != "_part"}
            if r.get("de") and r.get("_part"):
                base = f"{prefix}/de/{clean_id_part(r['de'])}/{clean_id_part(r['_part'])}"
                label = r.get("symbol") or r.get("label") or r.get("feature")
                p2 = {**prov, "contrast": r.get("contrast"), "feature": r.get("feature"), "query": r.get("query")}
                store.text(base + "/status", r["status"] + (f": {r['reason']}" if r.get("reason") else ""),
                           f"DE status of {label} in {r['de']}", p2)
                got = {"status": base + "/status"}
                if r["status"] == "tested":
                    for k, what in (("log2fc", f"log2FC of {label}, {r.get('contrast')}"),
                                    ("ci_low", f"95% CI low of the log2FC of {label}"),
                                    ("ci_high", f"95% CI high of the log2FC of {label}"),
                                    ("p", f"p-value of {label}"), ("fdr", f"BH FDR of {label}"),
                                    ("ave_expr", f"average log2 expression of {label}")):
                        v = r.get(k)
                        if isinstance(v, float) and np.isfinite(v):
                            store.number(f"{base}/{k}", v, "", what, p2)
                            got[k] = f"{base}/{k}"
                out["ids"] = got
            rows.append(out)
        store.table(f"{prefix}/lookup/{name}", tab, "named genes / proteins in the DE results", prov)
    return {"rows": rows, "table": f"{prefix}/lookup/{name}", "_table": tab,
            "note": "status: tested, filtered (with the reason), not tested, not measured or not found; cite the ids "
                    "of each row"}
