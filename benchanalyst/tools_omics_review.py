"""The omics review card and prompt notes, shared by bulk RNA-seq and proteomics.

review_omics (interactive only, tools.INTERACTIVE_TOOLS): the scientist sees the design (each sample's group and
covariates, its QC: library size or identifications, median correlation, outlier flag, the sex check), the PCA, the
contrasts with their numbers of significant genes/proteins, and whether a QC outlier drives a result. They approve,
or change the outlier decision (exclude / include samples), the contrasts, the covariates/block, or the DE method;
the harness reruns the test with those choices, so what they decide is what the report cites.

A new version of a finished analysis ("Adjust", revise.regate) applies the same change to the recorded bulk_de /
prot_de calls (CHANGE_HOOKS), so the decision is kept when the analysis is redone without the model.
"""

import json

from .tools import INTERACTIVE_TOOLS, ToolError, tool

HELP = ("Each sample with its group, covariates and QC. Tick a sample to exclude it (an outlier the QC explains: "
        "degraded, contaminated, swapped), change the contrasts (B vs A), the covariates (e.g. batch) or the method, "
        "then apply; the test is rerun with your choices. Being an outlier alone is not a reason to exclude.")
RESPONSE_FORMAT = {"decision": "approve | adjust | reject", "exclude": ["sample", "..."], "include": ["sample"],
                   "contrasts": [["B", "A"]], "covariates": ["batch"], "block": "donor or null",
                   "method": "voom | trend | nb_glm | edger_ql (bulk RNA-seq only)", "comment": "text"}
KIND = "omics_design"

BULK_NOTE = """

The data folder holds bulk RNA-seq count tables:
- Use the bulk_ tools (not scrna_): bulk_load finds the count files by content (featureCounts, STAR ReadsPerGene, Salmon
  quant.sf / kallisto abundance with a tx2gene GTF or table, RSEM, nf-core merged tables, a genes x samples matrix) and
  reads the sample sheet when there is one; record_conditions for groups the sheet text gives; then bulk_qc (outliers,
  duplicated libraries, library sizes, the XIST/chrY sex check), bulk_filter with group_field, bulk_normalize (TMM),
  bulk_de with group_field, the sheet's contrasts ('treated - control'), its covariates (batch) and block for paired
  designs (donor); no method unless the sheet names one (edger_ql for groups of 4 or fewer, voom above); count files of
  different genomes are separate count batches, tested per batch (bulk_de does it; results <batch>__<b>_vs_<a>);
  batches are named from a sample-sheet column (strain) or the differing part of the file names: give bulk_load
  batch_names={file: name} when the sheet names them otherwise, and write the count_batch field, never relabel by hand;
  up/down counts at the sheet's cut-offs: bulk_write_table(what='summary', fdr=..., min_lfc=...);
  bulk_genesets only with a GMT file in the folder; bulk_write_table(what='de', de='all' for every contrast) for the
  sheet's table, columns renaming to the sheet's names. Cite bulk/... IDs (counts of genes at
  FDR < 0.05 are bulk/de/<b>_vs_<a>/n_sig|n_up|n_down). TPM or log values are not counts: the analysis is refused, say
  so and ask for counts. Never drop an outlier yourself: report it and whether it drives the result (bulk_de checks);
  exclude only a sample the scientist decides on or a QC failure the findings show (a duplicate, a sex swap). With
  someone present, call review_omics after bulk_de and before writing tables.
- Pairing and batch factors (passage, donor, mouse, plate): give them as block, not covariates. Both are additive
  fixed effects, but block is always a factor (samples compared within each level), while a covariate written as
  numbers (passage 3, 4, 5) becomes one straight-line slope and leaves the pairing in the error. Use covariates for
  quantities whose linear effect is meant (age, RIN) and say in the report which you chose and why.
- Technical repeats (lanes, re-sequenced libraries, runs of one sample) are not replicates: give bulk_load
  replicate_of=<sheet column naming the biological sample> so they are summed; when the findings say runs look like
  repeats and the sheet does not say which belong together, never group them by order: report the limitation.
- One gene's result (log2FC, FDR, or why it was not tested, e.g. removed by the expression filter): bulk_lookup, not a
  custom step.
"""

PROT_NOTE = """

The data folder holds proteomics search-engine output:
- Use the prot_ tools: prot_load (MaxQuant proteinGroups, DIA-NN report/pg_matrix, FragPipe combined_protein,
  Spectronaut; it reads the sample sheet when there is one), record_conditions for groups the sheet text gives,
  prot_filter with group_field (contaminants, decoys, only-by-site, min valid values per group), prot_process
  (normalization 'auto' leaves MaxLFQ values as they are; TMT: give the reference channel), prot_qc,
  prot_missingness with group_field, prot_impute only if the sheet asks for imputation (method 'none' otherwise; with
  imputation, report the hits prot_de flags as depending on imputed values separately), prot_de with group_field, the
  sheet's contrasts and covariates (batch), prot_write_table(what='de'). Cite prot/... IDs. A sample with far fewer
  identifications or heavy keratin contamination is reported; exclude it only for a QC failure or on the scientist's
  decision. With someone present, call review_omics after prot_de and before writing tables.
- Pairing factors (donor, mouse, culture, passage) go in prot_de's block, not covariates: a covariate written as
  numbers is one straight-line slope, not a pairing. Say which you chose and why.
- Technical runs (repeated injections of one sample) are not replicates: give prot_load replicate_of=<sheet column
  naming the biological sample> so they are averaged (log2). If the sheet does not say which runs belong to which
  culture, never infer it from run order or names: treat each run as a sample and state that n may count technical
  runs.
- One protein's result (log2FC, FDR, or why it was not tested: filtered, too few observed values): prot_lookup, not a
  custom step.
"""


def _assay(ws):
    for name in ("bulkrna", "proteomics"):
        if name in ws.assays:
            return name, ws.assays[name]
    raise ToolError("no bulk RNA-seq or proteomics analysis to review (bulk_load / prot_load first)")


def change_from_response(assay, response):
    """A review answer as one change dict (kind omics_design)."""
    ch = {"kind": KIND, "key": f"{KIND}:{assay}", "assay": assay}
    for k in ("exclude", "include"):
        v = response.get(k)
        if v:
            ch[k] = [str(x) for x in (v if isinstance(v, list) else [v])]
    if response.get("contrasts"):
        ch["contrasts"] = response["contrasts"]
    for k in ("covariates", "block", "method"):
        if k in response and response[k] not in (None, "") or (k == "covariates" and response.get(k) == []):
            ch[k] = response[k]
    return ch if len(ch) > 3 else None


def change_text(c):
    parts = []
    if c.get("exclude"):
        parts.append("excluded " + ", ".join(c["exclude"]))
    if c.get("include"):
        parts.append("kept " + ", ".join(c["include"]))
    if c.get("contrasts"):
        parts.append("contrasts " + json.dumps(c["contrasts"]))
    if "covariates" in c:
        parts.append("covariates " + (", ".join(c["covariates"]) if c["covariates"] else "none"))
    if c.get("block"):
        parts.append(f"block {c['block']}")
    if c.get("method"):
        parts.append(f"method {c['method']}")
    return "design reviewed: " + "; ".join(parts)


def _apply_to_args(ws, args, ch, assay):
    for x in ch.get("exclude") or []:
        ws.excluded[x] = "excluded by the scientist at the design review"
    for x in ch.get("include") or []:
        ws.excluded.pop(x, None)
    new = dict(args)
    if ch.get("contrasts"):
        new["contrasts"] = ch["contrasts"]
    if "covariates" in ch:
        new["covariates"] = ch["covariates"] or None
    if ch.get("block"):
        new["block"] = ch["block"]
    if ch.get("method") and assay == "bulkrna":
        new["method"] = ch["method"]
    return new


def apply_change(ws, assay, s, ch):
    """Rerun the last DE with the change. Returns the DE result."""
    op = next((o for o in reversed(s.ops) if o["op"] == "de"), None)
    if op is None:
        raise ToolError("no DE step to redo")
    args = {k: v for k, v in op.items() if k != "op"}
    args = _apply_to_args(ws, args, ch, assay)
    args["excluded"] = list(ws.excluded)
    args["conditions"] = ws.conditions or args.get("conditions")
    before = {(f.code, tuple(f.samples), f.message) for f in s.all_findings()}
    try:
        res = s.de(**args)
    except ValueError as e:
        raise ToolError(f"the change could not be applied: {e}") from None
    new = [f for f in s.all_findings() if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


@tool("Show the scientist the design (samples, groups, covariates, QC and outliers, PCA), the contrasts and the DE "
      "summary, and wait for them to approve, exclude/include samples, or change the contrasts, covariates or method. "
      "Their changes are applied (the test is rerun) before you continue: use the values it returns. Call it after "
      "bulk_de or prot_de and before writing tables or the report.",
      {"note": {"type": "string", "description": "what you want the scientist to look at"}})
def review_omics(ws, note=""):
    from .tools_review import NO_REVIEWER, _ask, note_applied
    assay, s = _assay(ws)
    if not s.de_runs:
        raise ToolError("run bulk_de / prot_de first: the review shows the design and its results")
    request = {"kind": "omics", "title": "Check the design, contrasts and outliers", "note": note, "help": HELP,
               "response_format": RESPONSE_FORMAT, **s.review_payload()}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "adjust":
        ch = change_from_response(assay, response)
        if ch is None:
            out["instruction"] = "No change was given; treat it as approved. Continue."
            return out
        res = apply_change(ws, assay, s, ch)
        note_applied(ws, [ch])
        out["applied"] = change_text(ch)
        out["now"] = {"contrasts": res.get("contrasts"), "design": res.get("design")}
        out["findings"] = res.get("findings")
        out["instruction"] = ("The scientist's choices are applied and the test was rerun (same artifact IDs, new "
                              "values). Write tables and the report from the new values and say in the report what "
                              "the scientist decided (excluded samples, contrasts, covariates).")
    elif response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the design. Read the comment, redo the steps it is about "
                              "(conditions, contrasts, covariates) and call review_omics again.")
    else:
        out["instruction"] = "Approved as it is. Continue; mention in the report that the design was reviewed."
    return out


INTERACTIVE_TOOLS.add("review_omics")


def review_changes(response):
    """revise.changes_from_review for kind 'omics' (Adjust on a finished analysis)."""
    ch = change_from_response(response.get("assay") or "bulkrna", response)
    return [ch] if ch else []


def _regate_hook(ws, name, args, changes):
    if name not in ("bulk_de", "prot_de"):
        return None
    assay = "bulkrna" if name == "bulk_de" else "proteomics"
    mine = [c for c in changes if c.get("kind") == KIND and c.get("assay", assay) == assay]
    if not mine:
        return None
    new = dict(args)
    for c in mine:
        new = _apply_to_args(ws, new, c, assay)
    if "method" in new and name == "prot_de":
        new.pop("method")
    return new, {c.get("key") or f"{KIND}:{assay}" for c in mine}


def _has_de(assay):
    return lambda ws: assay in ws.assays and bool(ws.assays[assay].de_runs)


def _any_de(ws):
    return any(a in ws.assays and ws.assays[a].de_runs for a in ("bulkrna", "proteomics"))


def _register_with_revise():
    """Hook into revise (new versions without the model) and the review lists of tools.py; idempotent. revise calls
    this once it has finished importing when this module was imported while revise was mid-import."""
    import sys
    rev = sys.modules.get("benchanalyst.revise")
    if rev is not None and not hasattr(rev, "REVIEW_TOOLS"):   # revise mid-import: it calls this once complete
        return False
    from . import revise
    from . import tools as T
    revise.SKIP_ON_REPLAY.add("review_omics")
    if _regate_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.append(_regate_hook)
    revise.CHANGE_TEXT[KIND] = change_text
    for key, assay in (("bulkrna.review", "bulkrna"), ("proteomics.review", "proteomics")):
        if not any(r[0] == "review_omics" and r[2] == key for r in T.REVIEW_FOR):   # finish asks for the review
            T.REVIEW_FOR = T.REVIEW_FOR + (("review_omics", "omics", key, _has_de(assay)),)
    if not any(r[0] == "review_omics" for r in revise.REVIEW_TOOLS):              # "Adjust" on a finished analysis
        revise.REVIEW_TOOLS = revise.REVIEW_TOOLS + (("review_omics", _any_de),)
    return True


_register_with_revise()
