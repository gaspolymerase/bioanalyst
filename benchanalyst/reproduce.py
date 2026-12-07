"""Reproduce a published analysis on its public data.

1. dossier(identifier): what BenchAnalyst reads from the paper. The paper's record (Europe PMC), whether its full
   text is open, the methods parameters with the sentence each was read from (paper_methods.py), the methods it names
   (and whether BenchAnalyst does the same), the counts it reports, and the public datasets it points to: accessions in
   its data-availability text and full text, Europe PMC's text-mined accessions, and CELLxGENE collections with the
   paper's DOI (which carry the authors' own cell-type labels).
2. prepare(dossier, db, accession, files, params, root): the data fetched into the lab's library (connectors.fetch),
   an experiment.md written from the paper, and reproduction.json (paper, parameters with quotes, what is compared).
3. A run: the paper pipeline (run_pipeline: the analysis steps with the paper's parameters, no model) or the agent
   with the parameters pinned as settings and the paper's methods in its instructions (agent_instructions).
4. compare(run_dir): the run against the paper. Parameter by parameter (used vs stated), the authors' cell types
   (agreement, ARI, and each type's share of cells, published vs reproduced, matched through the Cell Ontology), and
   the counts the paper reports that this dataset can show. Written as reproduction_result.json and REPRODUCTION.md in
   the run folder.

Reading methods is implemented for single-cell RNA-seq; for other assays the dossier still lists the paper's data and
counts, and the parameters are set by hand.
"""

import json
import re
import time
from pathlib import Path

from . import connectors as C
from . import paper_methods as PM

SPEC = "reproduction.json"
RESULT = "reproduction_result.json"
LABEL_COLUMNS = ("author_cell_type", "cell_type_original", "celltype", "cell_type")   # authors' labels, most specific first
DONOR_COLUMNS = ("donor_id", "donor", "patient", "individual", "sample", "sample_id")


class ReproduceError(ValueError):
    """The paper or its data cannot be used as asked; the message says why."""


# ------------------------------------------------------------------ 1. the dossier
def _assay_of_paper(text):
    t = text.lower()
    if re.search(r"single[- ](cell|nucle)|scrna|snrna|10x genomics|chromium", t):
        return "scrna"
    if re.search(r"flow cytometr|facs|cytof|mass cytometr", t):
        return "flow"
    if re.search(r"qpcr|rt-pcr|real-time pcr", t):
        return "qpcr"
    if re.search(r"western blot|immunoblot", t):
        return "westernblot"
    if re.search(r"immunohisto|immunofluoresc|microscop", t):
        return "ihc"
    return None


def dossier(identifier):
    E = C.connector("europepmc")
    paper = E.find(identifier)
    ft = E.full_text(paper["pmcid"]) if paper.get("pmcid") else None
    sections = ft["sections"] if ft else [{"title": "Abstract", "kind": "abstract", "text": paper.get("description") or ""}]
    alltext = "\n".join(s["text"] for s in sections)
    assay = _assay_of_paper((paper.get("title") or "") + " " + alltext[:60000])
    out = {"paper": paper, "full_text": bool(ft), "assay": assay,
           "n_methods_sections": sum(1 for s in sections if s["kind"] == "methods"),
           "data_availability": (ft or {}).get("data_availability") or "",
           "parameters": PM.scrna_parameters(sections) if assay == "scrna" and ft else [],
           "methods": PM.scrna_methods(sections) if assay == "scrna" and ft else [],
           "claims": PM.claims(sections), "datasets": [], "notes": []}
    if not ft and (paper.get("extra") or {}).get("open_access"):
        out["notes"].append("The paper is open access but its full text could not be fetched just now ("
                            + "; ".join(getattr(E, "last_full_text_errors", [])[:2]) + "). Try again in a few minutes.")
    elif not ft:
        out["notes"].append("The full text is not open access: only the abstract was read. Enter the parameters from "
                            "the paper's methods by hand.")
    elif not out["n_methods_sections"]:
        out["notes"].append("The open full text has no methods section (an author manuscript without methods?).")
    if ft:
        out["full_text_source"] = ft.get("source")
    # the datasets: data availability first, then the rest of the text, text mining, CELLxGENE by DOI
    refs = []
    for text in (out["data_availability"], alltext):
        for db, acc in C.resolve(text):
            if db not in ("europepmc", "pubmed", "crossref", "biorxiv") and (db, acc) not in refs:
                refs.append((db, acc))
    if paper.get("pmcid"):
        for a in E.accessions(paper["pmcid"]):
            if (a["db"], a["accession"]) not in refs:
                refs.append((a["db"], a["accession"]))
    if paper.get("doi"):
        try:
            for c in C.connector("cellxgene").by_doi(paper["doi"]):
                if ("cellxgene", c["accession"]) not in refs:
                    refs.insert(0, ("cellxgene", c["accession"]))
        except C.http.NetError as e:
            out["notes"].append(f"CELLxGENE could not be searched: {e}")
    for db, acc in refs[:12]:
        if db == "controlled":
            out["datasets"].append({"db": db, "accession": acc, "access": "controlled", "title": C.controlled_note(acc),
                                    "files": []})
            continue
        try:
            rec = C.get(db, acc)
            fl = C.files(db, acc)
            rec["files"] = fl[:400]
            rec["n_files"] = len(fl)
            rec["fits"] = sorted({f["assay"] for f in fl if f.get("assay")})
            out["datasets"].append(rec)
        except (C.http.NetError, KeyError, ValueError) as e:
            out["datasets"].append({"db": db, "accession": acc, "error": str(e)[:300], "files": []})
    return out


# ------------------------------------------------------------------ 2. the experiment
def _obs_columns(h5ad):
    import anndata as ad
    a = ad.read_h5ad(h5ad, backed="r")
    try:
        obs = a.obs
        label = next((c for c in LABEL_COLUMNS if c in obs.columns), None)
        donor = next((c for c in DONOR_COLUMNS if c in obs.columns), None)
        tissue = str(obs["tissue"].iloc[0]) if "tissue" in obs.columns else None
        info = {"n_cells": int(a.n_obs), "label_column": label, "donor_column": donor, "tissue": tissue,
                "n_labels": int(obs[label].nunique()) if label else None,
                "n_donors": int(obs[donor].nunique()) if donor else None}
        for c in ("disease", "condition", "development_stage", "sex"):
            if c in obs.columns and 1 < obs[c].nunique() <= 8:
                info.setdefault("fields", {})[c] = sorted(map(str, obs[c].unique()))
        return info
    finally:
        try:
            a.file.close()
        except Exception:  # noqa: BLE001
            pass


def _sheet(paper, dataset, info, params, methods):
    cite = " · ".join(x for x in (paper.get("authors"), paper.get("journal"), str(paper.get("date") or "")[:4],
                                  f"doi:{paper['doi']}" if paper.get("doi") else None) if x)
    lines = [f"# Reproduction: {paper.get('title')}", "", f"Paper: {cite}.",
             f"Data: {dataset['label']} {dataset['accession']} ({dataset.get('url') or ''}), "
             f"{info.get('n_cells', '?'):,} cells" + (f" from {info['n_donors']} donors ({info['donor_column']})" if info.get("donor_column") else "") + ".",
             "", "## Question", "",
             "Reproduce the authors' analysis of these cells with the parameters stated in the paper's methods: QC, "
             "normalization, highly variable genes, PCA, neighbours and clustering, then cell types. Report the cell "
             "types found and each type's share of cells per donor."]
    if info.get("fields"):
        lines += ["", "Sample fields in the data: " + "; ".join(f"{k}: {', '.join(v)}" for k, v in info["fields"].items()) + "."]
    lines += ["", "## Parameters from the paper", ""]
    for p in params:
        lines.append(f"- {p['label']}: **{p['value']}** — “{p['quote'][:300]}” ({p.get('section') or 'methods'})")
    unsupported = [m for m in methods if m.get("supported") is False]
    if unsupported:
        lines += ["", "Methods the paper used that BenchAnalyst does differently:"]
        lines += [f"- {m['value']}: {m['note']}" for m in unsupported]
    lines += ["", "## Outputs", "", "- cell_labels.csv: cell_id, cell_type",
              "- proportions.csv: one row per sample and cell type (sample, cell_type, pct_of_cells)", ""]
    return "\n".join(lines)


def prepare(dos, db, accession, root, files=None, params=None, max_bytes=C.DEFAULT_MAX_BYTES, progress=None):
    """Fetch the chosen dataset into <root> and write experiment.md and reproduction.json there. params: the
    parameter values to use ({key: value}); the paper's are used for the keys not given (None removes one)."""
    if dos.get("assay") not in ("scrna", None):
        raise ReproduceError(f"reading and running a paper's methods is implemented for single-cell RNA-seq; this paper "
                             f"looks like {dos['assay']}: fetch its data and set the analysis up by hand")
    got = C.fetch(db, accession, root, names=files, max_bytes=max_bytes, progress=progress)
    folder = Path(got["folder"])
    h5 = [Path(f["path"]) for f in got["files"] if str(f["path"]).endswith(".h5ad")]
    if not h5:
        raise ReproduceError("the fetched files hold no .h5ad; a paper pipeline needs one (10x folders: analyze by hand)")
    info = _obs_columns(h5[0])
    chosen = {p["key"]: p["value"] for p in dos.get("parameters") or []}
    for k, v in (params or {}).items():
        if v is None:
            chosen.pop(k, None)
        else:
            chosen[k] = v
    used = []
    for p in dos.get("parameters") or []:
        if p["key"] in chosen:
            used.append({**p, "value": chosen[p["key"]], "edited": chosen[p["key"]] != p["value"]})
    for k, v in chosen.items():
        if not any(u["key"] == k for u in used):
            used.append({"key": k, "label": PM.LABEL.get(k, k), "value": v, "setting": PM.SETTING.get(k),
                         "quote": "set by the scientist", "section": None, "how": "by hand", "others": [], "edited": True})
    ds = {"db": db, "label": C.connector(db).label, "accession": accession, "url": got["source"].get("url"),
          "files": [f["name"] for f in got["files"]], "h5ad": h5[0].name}
    spec = {"version": 1, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "paper": dos["paper"], "dataset": ds,
            "data": info, "parameters": used, "methods": dos.get("methods") or [], "claims": dos.get("claims") or [],
            "targets": ([{"what": "author_labels", "file": h5[0].name, "column": info["label_column"]}]
                        if info.get("label_column") else [])
                       + [c for c in dos.get("claims") or [] if _claim_target(c)]}
    (folder / SPEC).write_text(json.dumps(spec, indent=1, default=str))
    (folder / "experiment.md").write_text(_sheet(dos["paper"], ds, info, used, dos.get("methods") or []))
    return {"folder": str(folder), "spec": spec}


def _claim_target(c):
    """A reported count worth comparing: from the abstract or results (or a cell count after QC), not a protocol
    number from the methods (cells loaded per lane, cells per well, ...)."""
    sec = (c.get("section") or "").lower()
    in_text = not re.search(r"method|procedure|protocol|material|supplement", sec)
    if c["what"] == "cells":
        return (c.get("after_qc") or in_text) and c["value"] >= 1000
    return c["what"] in ("clusters", "cell types", "donors") and in_text


def settings_from_spec(spec):
    """The paper's parameters as pinned BenchAnalyst settings (for an agent run)."""
    return {p["setting"]: p["value"] for p in spec.get("parameters") or [] if p.get("setting")}


def agent_instructions(spec):
    p = spec["paper"]
    lines = [f"This analysis reproduces a published study: {p.get('title')} ({p.get('journal')}, {str(p.get('date'))[:4]}, "
             f"doi:{p.get('doi')}). Use the parameters the paper states (pinned in the settings); do not tune them to "
             "the data. Where the paper used a method the tools do not have, use the closest tool and say so in the "
             "report."]
    for q in spec.get("parameters") or []:
        if not q.get("setting"):
            lines.append(f"The paper also states: {q['label']} = {q['value']} (“{q['quote'][:200]}”): pass it to the "
                         "matching tool argument.")
    return "\n".join(lines)


# ------------------------------------------------------------------ 3. the paper pipeline (no model)
class _Policy:
    """The tool calls of the paper pipeline, given to agent.analyze as its "model", so the run is an ordinary
    BenchAnalyst run (trajectory, recipe, verifier, citations, reproduce.py) that the app opens and adjusts."""

    def __init__(self, spec):
        from types import SimpleNamespace
        self.spec, self.n = spec, 0
        self.steps = self._steps()
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def _steps(self):
        sp = self.spec
        p = {q["key"]: q["value"] for q in sp.get("parameters") or []}
        info = sp.get("data") or {}
        load = {"files": [sp["dataset"]["h5ad"]]}
        if info.get("donor_column"):
            load["sample_key"] = info["donor_column"]
        doublets = bool(p.get("remove_doublets"))
        filt_keys = ("min_genes", "max_genes", "min_counts", "max_counts", "max_pct_mito")
        proc = {k: p[k] for k in ("n_hvg", "n_pcs", "resolution", "n_neighbors") if k in p}
        proc["umap"] = True

        def filt(messages):
            res = _last_json(messages)
            th = {k: p[k] for k in filt_keys if k in p}
            if not th:                                      # the paper states no thresholds: the tools' suggestion
                th = {k: v for k, v in (res.get("suggested_thresholds") or {}).items() if v is not None}
            scored = doublets and not str(res.get("doublets") or "").startswith("skipped")
            return [("scrna_filter", {**th, "remove_doublets": scored})]

        def annotate(messages):
            args = {"accept_suggested": True}
            if info.get("tissue"):
                args["tissue"] = info["tissue"]
            return [("scrna_annotate", args)]

        def ack(messages):
            res = _last_json(messages)
            return [("acknowledge", {"key": f["key"], "handling": "reproduction run with the paper's parameters: "
                                     "reported as found"}) for f in res.get("open_findings") or []] or [("list_artifacts", {"prefix": "scrna/qc"})]

        report = ("Reproduction with the paper's parameters: [[scrna/qc/n_cells_after_filter]] cells passed QC, "
                  "[[scrna/clusters/n_clusters]] clusters. The comparison with the authors' results is in REPRODUCTION.md.")
        return [[("scrna_load", load)], [("scrna_qc_summary", {"doublets": doublets})], filt,
                [("scrna_process", proc)], [("scrna_markers", {})], annotate,
                [("scrna_write_table", {"filename": "cell_labels.csv", "what": "cell_labels"}),
                 ("scrna_write_table", {"filename": "proportions.csv", "what": "proportions", "format": "long"})],
                [("verify", {})], ack, ack, [("finish", {"report": report})], [("finish", {"report": report})]]

    def create(self, model, messages, tools=None, **kw):
        from types import SimpleNamespace
        if tools is None:                                  # the critic: nothing to add for a scripted run
            msg = SimpleNamespace(content='{"issues": []}', tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], usage=None)
        step = self.steps[min(self.n, len(self.steps) - 1)]
        self.n += 1
        if callable(step):
            step = step(messages)
        msg = SimpleNamespace(content="", tool_calls=[
            SimpleNamespace(id=f"p{self.n}_{j}", function=SimpleNamespace(name=nm, arguments=json.dumps(a)))
            for j, (nm, a) in enumerate(step)])
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0))


def _last_json(messages):
    for m in reversed(messages):
        if m.get("role") == "tool":
            try:
                return json.loads(m.get("content") or "{}")
            except json.JSONDecodeError:
                return {}
    return {}


def run_pipeline(data_dir, out_dir, cfg=None, event_log=None):
    """The paper pipeline: an ordinary run whose steps are the paper's (no model), then the comparison."""
    from . import agent
    spec = json.loads((Path(data_dir) / SPEC).read_text())
    cfg = cfg or agent.AgentConfig()
    import dataclasses
    cfg = dataclasses.replace(cfg, model="paper-pipeline", max_turns=max(cfg.max_turns, 24))
    meta = agent.analyze(data_dir, out_dir, cfg, client=_Policy(spec), event_log=event_log)
    try:
        compare(out_dir, data_dir)
    except Exception as e:  # noqa: BLE001 - the run stands; the comparison says why it failed
        (Path(out_dir) / RESULT).write_text(json.dumps({"error": f"{type(e).__name__}: {e}"}))
    return meta


# ------------------------------------------------------------------ 4. the comparison
def _stored(store, aid):
    a = store.get(aid) if store else None
    if a is None:
        return None
    v = a.value
    return int(v) if isinstance(v, float) and v.is_integer() else v


def compare(run_dir, data_dir=None):
    import anndata as ad
    import numpy as np
    import pandas as pd
    from sklearn.metrics import adjusted_rand_score
    from .artifacts import ArtifactStore
    from .ontology import Ontology
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    data_dir = Path(data_dir or meta["data_dir"])
    spec = json.loads((data_dir / SPEC).read_text())
    store = ArtifactStore.load(run_dir)
    rec = json.loads((run_dir / "recipe.json").read_text())
    ops = ((rec.get("assays") or {}).get("scrna") or {}).get("ops") or []
    last = {o["op"]: o for o in ops}
    used_ops = {**(last.get("filter") or {}), **(last.get("process") or {})}
    params = []
    for p in spec.get("parameters") or []:
        used = used_ops.get(p["key"])
        same = used is not None and (float(used) == float(p["value"]) if not isinstance(p["value"], bool) else bool(used) == p["value"])
        params.append({"label": p["label"], "paper": p["value"], "used": used, "same": bool(same), "quote": p["quote"],
                       "section": p.get("section"), "edited": p.get("edited")})
    out = {"paper": spec["paper"], "dataset": spec["dataset"], "parameters": params, "targets": [],
           "methods_differ": [m for m in spec.get("methods") or [] if m.get("supported") is False],
           "run": run_dir.name, "finished": meta.get("finished")}
    labels_file = run_dir / "cell_labels.csv"
    for t in spec.get("targets") or []:
        if t.get("what") == "author_labels" and labels_file.exists():
            a = ad.read_h5ad(data_dir / t["file"], backed="r")
            obs = a.obs[[t["column"]]].copy()
            obs.index = obs.index.astype(str)
            try:
                a.file.close()
            except Exception:  # noqa: BLE001
                pass
            pred = pd.read_csv(labels_file, dtype=str).set_index("cell_id")["cell_type"]
            m = obs.join(pred.rename("pred"), how="left")
            m["pred"] = m["pred"].fillna("removed")
            kept = m[m["pred"].str.lower() != "removed"]
            ari = float(adjusted_rand_score(kept[t["column"]].astype(str), kept["pred"].astype(str))) if len(kept) else None
            onto = Ontology()

            def cl(name):
                try:
                    hit = onto.match(str(name))
                    return (hit or {}).get("id") if isinstance(hit, dict) else (hit[0] if hit else None)
                except Exception:  # noqa: BLE001
                    return None
            pub_lab, rep_lab = kept[t["column"]].astype(str), kept["pred"].astype(str)
            pub = pub_lab.value_counts(normalize=True) * 100
            rep = rep_lab.value_counts(normalize=True) * 100
            # each reproduced label stands for the published type most of its cells have; a published type's
            # reproduced share is the share of the labels that stand for it (the authors' granularity)
            ct = pd.crosstab(rep_lab, pub_lab)
            stands_for = ct.idxmax(axis=1)
            rows = []
            for name, pct in pub.items():
                mine = [r for r, p_ in stands_for.items() if p_ == name]
                share = float(rep[mine].sum()) if mine else 0.0
                col = ct[name] / ct[name].sum() * 100
                called = [{"label": r, "pct_of_type": round(float(v), 1)} for r, v in col.sort_values(ascending=False).items() if v >= 5][:3]
                same_name = any((cl(r) or r.lower()) == (cl(name) or name.lower()) for r in rep_lab.unique()
                                if (cl(r) or r.lower()) == (cl(name) or name.lower()))
                rows.append({"type": name, "published_pct": round(float(pct), 2),
                             "reproduced_pct": round(share, 2), "called": called, "labels": mine,
                             "same_name": same_name, "matched": bool(mine)})
            named = np.mean([(cl(a_) or a_.lower()) == (cl(b_) or b_.lower())
                             for a_, b_ in zip(pub_lab, rep_lab)]) if len(kept) else None
            purity = float((ct.max(axis=1).sum()) / ct.values.sum()) if ct.size else None
            out["targets"].append({"what": "author_labels", "column": t["column"], "cells": int(len(m)),
                                   "cells_kept": int(len(kept)), "ari": round(ari, 3) if ari is not None else None,
                                   "named_agreement_pct": round(100 * float(named), 1) if named is not None else None,
                                   "purity_pct": round(100 * purity, 1) if purity is not None else None,
                                   "n_published_types": int(pub.size), "n_reproduced_types": int(rep.size),
                                   "types": rows,
                                   "verdict": None if ari is None else ("close" if ari >= 0.7 else "partly" if ari >= 0.4 else "far")})
        elif t.get("what") in ("cells", "clusters", "cell types", "donors"):
            n_data = (spec.get("data") or {}).get("n_cells")
            if t["what"] == "cells":
                got = _stored(store, "scrna/qc/n_cells_after_filter")
                note = (f"the paper's count is for the whole study; this dataset has {n_data:,} cells"
                        if n_data and t["value"] > n_data * 1.02 else None)
            elif t["what"] == "clusters":
                got, note = _stored(store, "scrna/clusters/n_clusters"), "cluster counts depend on the subset and resolution"
            elif t["what"] == "cell types":
                got, note = len(set(pd.read_csv(labels_file)["cell_type"]) - {"removed"}) if labels_file.exists() else None, None
            else:
                got, note = (spec.get("data") or {}).get("n_donors"), "donors in this dataset"
            out["targets"].append({"what": t["what"], "published": t["value"], "reproduced": got, "quote": t["quote"],
                                   "section": t.get("section"), "note": note,
                                   "whole_study": bool(note and "whole study" in note) or t["what"] == "donors",
                                   "comparable": note is None})
    (run_dir / RESULT).write_text(json.dumps(out, indent=1, default=str))
    (run_dir / "REPRODUCTION.md").write_text(markdown(out))
    return out


def markdown(r):
    p = r["paper"]
    lines = [f"# Reproduction of {p.get('title')}", "",
             f"{p.get('authors') or ''}. {p.get('journal') or ''} {str(p.get('date') or '')[:4]}. doi:{p.get('doi')}", "",
             f"Data: {r['dataset']['label']} {r['dataset']['accession']} ({r['dataset'].get('h5ad')}). "
             f"Run: {r['run']} ({'finished' if r.get('finished') else 'did not finish'}).", "", "## Parameters", "",
             "| Parameter | Paper | Used | | Where the paper says it |", "|---|---|---|---|---|"]
    for q in r["parameters"]:
        lines.append(f"| {q['label']} | {q['paper']} | {q['used'] if q['used'] is not None else 'n/a'} | "
                     f"{'same' if q['same'] else 'differs'}{' (edited)' if q.get('edited') else ''} | “{q['quote'][:160]}” |")
    if r.get("methods_differ"):
        lines += ["", "Methods the paper used that BenchAnalyst does differently:", ""]
        lines += [f"- {m['value']}: {m['note']}" for m in r["methods_differ"]]
    for t in r["targets"]:
        if t["what"] == "author_labels":
            lines += ["", "## The authors' cell types", "",
                      f"{t['cells_kept']:,} of {t['cells']:,} cells kept. Agreement with the authors' labels "
                      f"(`{t['column']}`): ARI {t['ari']} ({t['verdict']}); {t['purity_pct']}% of cells share a reproduced label "
                      f"with mostly their own published type; the same Cell Ontology name for {t['named_agreement_pct']}% of "
                      f"cells (low when the authors' labels are broader or finer than the reference's). "
                      f"{t['n_reproduced_types']} types found, {t['n_published_types']} published.", "",
                      "| Published type | % published | % reproduced | Its cells were called |", "|---|---|---|---|"]
            for x in t["types"]:
                called = ", ".join(f"{c['label']} {c['pct_of_type']}%" for c in x["called"])
                lines.append(f"| {x['type']} | {x['published_pct']} | {x['reproduced_pct']} | {called or 'mixed'} |")
    counts = [t for t in r["targets"] if t["what"] != "author_labels"]
    comp = [t for t in counts if t.get("comparable")]
    whole = [t for t in counts if not t.get("comparable")]
    if comp:
        lines += ["", "## Counts the paper states, beside this run (read the quote: a count can be about another subset or modality)", "", "| What | Paper | This run | Where |", "|---|---|---|---|"]
        for t in comp:
            lines.append(f"| {t['what']} | {t['published']:,} | {t['reproduced'] if t['reproduced'] is not None else '—'} | "
                         f"“{t['quote'][:140]}” |")
    if whole:
        lines += ["", "## Counts about the whole study (this dataset is part of it)", "", "| What | Paper | This dataset | Note |", "|---|---|---|---|"]
        for t in whole:
            lines.append(f"| {t['what']} | {t['published']:,} | {t['reproduced'] if t['reproduced'] is not None else '—'} | {t['note'] or ''} |")
    lines += ["", "Bands used for the label agreement: close (ARI ≥ 0.7), partly (0.4-0.7), far (< 0.4); they are "
              "BenchAnalyst's descriptive bands, not a test.", ""]
    return "\n".join(lines)
