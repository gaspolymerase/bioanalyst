"""Demo analyses of bulk RNA-seq and proteomics (scripted, no model) for the browser walk-through: a finished bulk
RNA-seq analysis (nf-core counts, a planted sex swap, GSEA on a demo GMT), a finished proteomics analysis (MaxQuant
LFQ, a keratin-heavy sample, down-shift imputation with its sensitivity check), and a bulk RNA-seq analysis that waits
at its design review (a planted outlier sample). Every number comes from the tools."""

import json
import re

from demo_assays import _ack, _ack_rest, _finished

from benchanalyst.synth_bulkrna import make_counts, write_gmt
from benchanalyst.synth_proteomics import make_proteins

REVIEW_KEY = "design review demo"
BULK_TITLE = "Bulk RNA-seq, treated vs control"
PROT_TITLE = "Proteomics, treated vs control"
REVIEW_TITLE = "Bulk RNA-seq, waiting for the design review"


def _ack_all(messages):
    """Acknowledge every open finding (verify's open_findings, or a refused finish's list)."""
    res = messages[-1]["content"]
    try:
        keys = [f["key"] for f in json.loads(res).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = list(dict.fromkeys(re.findall(r'"key": "([^"]+)"', res)))
    return [("acknowledge", {"key": k, "handling": "reported in the data-quality section"}) for k in keys] \
        or [("list_artifacts", {"prefix": "bulk/de"})]


def bulk_steps(swapped, review=False):
    report = ("## Result\n\n[[bulk/de/treated_vs_control/n_sig]] genes were differentially expressed in treated vs "
              "control at FDR 0.05 ([[bulk/de/treated_vs_control/n_up]] up, [[bulk/de/treated_vs_control/n_down]] "
              "down; limma-voom on TMM-normalized counts, design ~ condition).\n\n"
              + ("## Data quality\n\n" + (f"The sex check found a mismatch for {swapped}: XIST and chrY expression "
                                          "contradict the sheet's sex; the sample is reported with this caveat.\n"
                                          if swapped else "The design was reviewed by the scientist.\n")))
    return [
        [("read_file", {"name": "experiment.md"})],
        "I will load the count table and the sample sheet, check the samples, then test treated against control.",
        [("bulk_load", {})], [("bulk_qc", {})],
        [("bulk_filter", {"group_field": "condition"})], [("bulk_normalize", {"method": "tmm"})],
        [("bulk_de", {"group_field": "condition", "contrasts": "treated - control"})],
        *([[("review_omics", {"note": "One treated sample is an outlier on the PCA; please decide whether it stays."})]]
          if review else []),
        *([] if review else [[("bulk_genesets", {"gmt": "demo_sets.gmt"})]]),
        [("bulk_write_table", {"filename": "de_results.csv", "what": "de"})],
        [("verify", {})], _ack_all, _ack_rest,
        [("finish", {"report": report})]]


def prot_steps(heavy):
    report = ("## Result\n\n[[prot/de/treated_vs_control/n_sig]] proteins changed in abundance in treated vs control "
              "(FDR 0.05); [[prot/de/treated_vs_control/n_imputation_dependent]] of them are significant only with "
              "imputed values and are reported separately.\n\n## Data quality\n\n"
              f"{heavy} has a high keratin contaminant share; contaminants were filtered out before testing.\n")
    return [
        [("read_file", {"name": "experiment.md"})],
        [("prot_load", {})], [("prot_filter", {"group_field": "condition"})], [("prot_process", {})],
        [("prot_qc", {})], [("prot_missingness", {"group_field": "condition"})],
        [("prot_impute", {"method": "downshift"})],
        [("prot_de", {"group_field": "condition"})],
        [("prot_write_table", {"filename": "proteins_de.csv", "what": "de"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": report})]]


def review_folder(data):
    d = data / "rnaseq-review"
    tr = make_counts(d, fmt="nfcore", plant=("outlier",), seed=31, n_per_group=4)
    (d / "experiment.md").write_text((d / "experiment.md").read_text().replace(
        "# Bulk RNA-seq, treated vs control", f"# Bulk RNA-seq, treated vs control ({REVIEW_KEY})"))
    return d, tr


def seed(home, data):
    """The finished bulk RNA-seq and proteomics analyses. Returns {title: (run id, finished)}."""
    out = {}
    b = data / "rnaseq-treated"
    tr = make_counts(b, fmt="nfcore", plant=("sex_swap",), seed=21, n_per_group=4)
    write_gmt(b / "demo_sets.gmt", tr)
    out[BULK_TITLE] = _finished(home, b, BULK_TITLE, bulk_steps(tr["samples"][1]))
    p = data / "proteomics-lfq"
    tp = make_proteins(p, fmt="maxquant", plant=("contaminant_heavy", "imputation_hits"), seed=22)
    out[PROT_TITLE] = _finished(home, p, PROT_TITLE, prot_steps(tp["samples"][1]))
    return {k: (v[0], bool(v[1].get("finished"))) for k, v in out.items()}
