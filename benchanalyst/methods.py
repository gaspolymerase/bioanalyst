"""A methods section for a paper, written from what an analysis actually did.

Everything comes from the run folder: the recorded operations (recipe.json), the settings in force
(meta.json), the scientist's review decisions (reviews.json), exclusions, the model, and the versions
of the software installed. No language model writes this text, so every parameter in it is the value
that was used. The scientist edits it into their own words; the references at the end are the
software the analysis used.

    methods_markdown(run_dir) -> str          the text (also written to METHODS.md by write_methods)
    steps(run_dir) -> [str]                   the analysis as numbered steps (used by workflows)
"""

import json
import re
import statistics as st
from importlib import metadata
from pathlib import Path

from .assays import elisa as elisa_mod
from .assays import ihc as ihc_mod
from .assays import ihc_objects
from .assays import platereader as platereader_mod
from .assays import qpcr as qpcr_mod
from .assays import westernblot as wb_mod

PACKAGES = {"flow": ["flowio", "flowkit", "numpy", "scipy"], "elisa": ["numpy", "scipy", "pandas"],
            "scrna": ["scanpy", "anndata", "numpy", "scipy", "igraph", "leidenalg"],
            "ihc": ["scikit-image", "numpy", "scipy", "cellpose", "stardist"], "stats": ["scipy", "statsmodels"],
            "qpcr": ["numpy", "scipy", "pandas"], "platereader": ["numpy", "scipy", "pandas"],
            "westernblot": ["scikit-image", "numpy", "scipy", "tifffile"],
            "ihc3d": ["scikit-image", "numpy", "scipy", "tifffile"],
            "gel": ["scikit-image", "numpy", "scipy", "tifffile"],
            "calcium": ["scikit-image", "numpy", "scipy", "tifffile", "cellpose"]}   # calcium imaging
PACKAGES["survival"] = ["statsmodels", "numpy", "scipy", "pandas"]      # survival / tumour growth
PACKAGES.update({"bulkrna": ["numpy", "scipy", "pandas", "statsmodels"], "proteomics": ["numpy", "scipy", "pandas",
                                                                                     "statsmodels", "scikit-learn"]})
REFERENCES = {
    "flowkit": "White S, Quinn J, Enzor J, et al. FlowKit: a Python toolkit for integrated manual and automated "
               "cytometry analysis workflows. Front Immunol. 2021;12:768541.",
    "scanpy": "Wolf FA, Angerer P, Theis FJ. SCANPY: large-scale single-cell gene expression data analysis. "
              "Genome Biol. 2018;19:15.",
    "scrublet": "Wolock SL, Lopez R, Klein AM. Scrublet: computational identification of cell doublets in "
                "single-cell transcriptomic data. Cell Syst. 2019;8:281-291.",
    "leiden": "Traag VA, Waltman L, van Eck NJ. From Louvain to Leiden: guaranteeing well-connected communities. "
              "Sci Rep. 2019;9:5233.",
    "louvain": "Blondel VD, Guillaume JL, Lambiotte R, Lefebvre E. Fast unfolding of communities in large networks. "
               "J Stat Mech. 2008;2008:P10008.",
    "combat": "Johnson WE, Li C, Rabinovic A. Adjusting batch effects in microarray expression data using "
              "empirical Bayes methods. Biostatistics. 2007;8:118-127.",
    "celltypist": "Dominguez Conde C, Xu C, Jarvis LB, et al. Cross-tissue immune cell analysis reveals tissue-specific "
                  "features in humans. Science. 2022;376:eabl5197.",
    "limma": "Ritchie ME, Phipson B, Wu D, et al. limma powers differential expression analyses for "
             "RNA-sequencing and microarray studies. Nucleic Acids Res. 2015;43:e47.",
    "skimage": "van der Walt S, Schönberger JL, Nunez-Iglesias J, et al. scikit-image: image processing in "
               "Python. PeerJ. 2014;2:e453.",
    "deconv": "Ruifrok AC, Johnston DA. Quantification of histochemical staining by color deconvolution. "
              "Anal Quant Cytol Histol. 2001;23:291-299.",
    "cellpose": "Stringer C, Wang T, Michaelos M, Pachitariu M. Cellpose: a generalist algorithm for cellular "
                "segmentation. Nat Methods. 2021;18:100-106.",
    "cellpose_sam": "Pachitariu M, Rariden M, Stringer C. Cellpose-SAM: superhuman generalization for cellular "
                    "segmentation. bioRxiv. 2025. doi:10.1101/2025.04.28.651001.",
    "stardist": "Schmidt U, Weigert M, Broaddus C, Myers G. Cell detection with star-convex polygons. MICCAI 2018.",
    "costes": ("Costes SV, Daelemans D, Cho EH, Dobbin Z, Pavlakis G, Lockett S. Automatic and quantitative measurement "
               "of protein-protein colocalization in live cells. Biophys J. 2004;86:3993-4003."),
    "manders": ("Manders EMM, Verbeek FJ, Aten JA. Measurement of co-localization of objects in dual-colour confocal "
                "images. J Microsc. 1993;169:375-382."),
    "zprime": ("Zhang JH, Chung TDY, Oldenburg KR. A simple statistical parameter for use in evaluation and validation "
               "of high throughput screening assays. J Biomol Screen. 1999;4:67-73."),
    "livak": ("Livak KJ, Schmittgen TD. Analysis of relative gene expression data using real-time quantitative PCR and "
              "the 2^-ΔΔCT method. Methods. 2001;25:402-408."),
    "pfaffl": ("Pfaffl MW. A new mathematical model for relative quantification in real-time RT-PCR. Nucleic Acids Res. "
               "2001;29:e45."),
    "vandesompele": ("Vandesompele J, De Preter K, Pattyn F, et al. Accurate normalization of real-time quantitative "
                     "RT-PCR data by geometric averaging of multiple internal control genes. Genome Biol. 2002;3:research0034."),
    "andersen": ("Andersen CL, Jensen JL, Ørntoft TF. Normalization of real-time quantitative reverse transcription-PCR "
                 "data: a model-based variance estimation approach to identify genes suited for normalization, applied "
                 "to bladder and colon cancer data sets. Cancer Res. 2004;64:5245-5250."),
    "hellemans": ("Hellemans J, Mortier G, De Paepe A, Speleman F, Vandesompele J. qBase relative quantification "
                  "framework and software for management and automated analysis of real-time quantitative PCR data. "
                  "Genome Biol. 2007;8:R19."),
    "miqe": ("Bustin SA, Benes V, Garson JA, et al. The MIQE guidelines: minimum information for publication of "
             "quantitative real-time PCR experiments. Clin Chem. 2009;55:611-622."),
    # DNA gels
    "southern": "Southern EM. Measurement of DNA length by gel electrophoresis. Anal Biochem. 1979;100:319-323.",
    "elder_southern": ("Elder JK, Southern EM. Measurement of DNA length by gel electrophoresis II: comparison of methods "
                       "for relating mobility to fragment length. Anal Biochem. 1983;128:227-231."),
    "pchip": ("Fritsch FN, Carlson RE. Monotone piecewise cubic interpolation. SIAM J Numer Anal. 1980;17:238-246."),
    # calcium imaging
    "guizar": ("Guizar-Sicairos M, Thurman ST, Fienup JR. Efficient subpixel image registration algorithms. Opt Lett. "
               "2008;33:156-158."),
    "smith_hausser": ("Smith SL, Häusser M. Parallel processing of visual space by neighboring neurons in mouse visual "
                      "cortex. Nat Neurosci. 2010;13:1144-1149."),
    "bh": ("Benjamini Y, Hochberg Y. Controlling the false discovery rate: a practical and powerful approach to multiple "
           "testing. J R Stat Soc B. 1995;57:289-300."),
}
# bulk RNA-seq and proteomics
REFERENCES.update({
    "smyth": "Smyth GK. Linear models and empirical Bayes methods for assessing differential expression in microarray "
             "experiments. Stat Appl Genet Mol Biol. 2004;3:Article3.",
    "edger_ql": "Lun ATL, Chen Y, Smyth GK. It's DE-licious: a recipe for differential expression analyses of RNA-seq "
                "experiments using quasi-likelihood methods in edgeR. Methods Mol Biol. 2016;1418:391-416.",
    "voom": "Law CW, Chen Y, Shi W, Smyth GK. voom: precision weights unlock linear model analysis tools for RNA-seq "
            "read counts. Genome Biol. 2014;15:R29.",
    "tmm": "Robinson MD, Oshlack A. A scaling normalization method for differential expression analysis of RNA-seq "
           "data. Genome Biol. 2010;11:R25.",
    "filterbyexpr": "Chen Y, Lun ATL, Smyth GK. From reads to genes to pathways: differential expression analysis of "
                    "RNA-Seq experiments using Rsubread and the edgeR quasi-likelihood pipeline. F1000Research. "
                    "2016;5:1438.",
    "deseq2": "Love MI, Huber W, Anders S. Moderated estimation of fold change and dispersion for RNA-seq data with "
              "DESeq2. Genome Biol. 2014;15:550.",
    "bh": "Benjamini Y, Hochberg Y. Controlling the false discovery rate: a practical and powerful approach to multiple "
          "testing. J R Stat Soc B. 1995;57:289-300.",
    "gsea": "Subramanian A, Tamayo P, Mootha VK, et al. Gene set enrichment analysis: a knowledge-based approach for "
            "interpreting genome-wide expression profiles. Proc Natl Acad Sci USA. 2005;102:15545-15550.",
    "maxlfq": "Cox J, Hein MY, Luber CA, et al. Accurate proteome-wide label-free quantification by delayed "
              "normalization and maximal peptide ratio extraction, termed MaxLFQ. Mol Cell Proteomics. "
              "2014;13:2513-2526.",
    "perseus": "Tyanova S, Temu T, Sinitcyn P, et al. The Perseus computational platform for comprehensive analysis of "
               "(prote)omics data. Nat Methods. 2016;13:731-740.",
})


def _read(run, name, default=None):
    p = Path(run) / name
    try:
        return json.loads(p.read_text()) if p.exists() else default
    except json.JSONDecodeError:
        return default


def version(pkg):
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return None


def _num(x, nd=3):
    if isinstance(x, (int, float)):
        return f"{x:.{nd}g}"
    return str(x)


def _rule_thr(r, cut=None, transform=None):
    """A gate rule's cut-off as text, including a cut-off taken from a control tube (FMO/unstained). cut: the
    stored control cut-off {"gating": value, "raw": value} (from the run's artifacts); transform: the channel's
    transform text when it has one."""
    th = r.get("threshold", "auto")
    if th == "control" or (isinstance(th, dict) and isinstance(th.get("control"), str)):
        src = th if isinstance(th, dict) else r
        ctrl = src.get("control", "the control tube")
        cp = src.get("control_parent") or src.get("population")
        where = f" within {cp}" if cp else ""
        if src.get("percentile") is not None:
            txt = f"the {_num(src['percentile'])}th percentile of {r['channel']} in {ctrl}{where}"
        else:
            on = (" (on the transformed values)" if str(src.get("stat_scale", "")).lower() in
                  ("gating", "current", "transformed") else " (on the stored values)" if transform else "")
            txt = f"mean + {_num(src.get('k', src.get('sd', 3)))} SD of {r['channel']}{on} in {ctrl}{where}"
        if cut and cut.get("raw") is not None:
            txt += f", {_num(cut['raw'], 4)} on the stored scale"
            if transform and cut.get("gating") is not None:
                txt += f" ({_num(cut['gating'], 3)} on the {transform} scale)"
        return txt
    if str(r.get("units") or "").strip().lower() in ("raw", "stored", "linear"):
        return _thr(th) + " (stored scale" + (f", converted to the {transform} scale" if transform else "") + ")"
    return _thr(th)


def _density_text(d):
    frac = d.get("fraction", d) if isinstance(d, dict) else d
    pct = _num(100 * float(frac)) if isinstance(frac, (int, float)) else str(frac)
    txt = (f"a density gate keeping the densest {pct}% of events (FlowCal density2d-style: 2-D histogram on an "
           "asinh scale, Gaussian smoothing, densest bins until they hold the fraction)")
    if isinstance(d, dict) and d.get("valley"):
        txt += (", among the events above the forward-scatter density valley between debris and cells (found in each "
                "sample)")
    return txt


def _thr(th):
    """A threshold as text: one value, or the range of per-sample values."""
    if isinstance(th, dict):
        vals = [v for v in th.values() if isinstance(v, (int, float))]
        if not vals:
            return "chosen per sample"
        if max(vals) == min(vals):
            return _num(vals[0])
        return f"{_num(min(vals))}-{_num(max(vals))} (per sample; median {_num(st.median(vals))})"
    if th == "auto":
        return "the deepest density valley in each sample"
    return _num(th)


# ------------------------------------------------------------------- flow
def flow_text(rec, reviews, excluded, cuts=None):
    """cuts: {(gate, channel): {"gating": value, "raw": value}}, the control cut-offs the run stored."""
    ops = rec.get("ops", [])
    cuts = cuts or {}
    s = []
    panel = next((o["panel"] for o in ops if o["op"] == "declare_panel"), None)
    if panel:
        s.append("The staining panel was " + ", ".join(f"{v} ({k})" for k, v in panel.items()) + ".")
    comp = [o for o in ops if o["op"] == "compensate"]
    if comp:
        m = comp[-1].get("matrix", "file")
        if isinstance(m, dict):
            s.append("Spectral spillover was compensated before gating with a spillover matrix supplied by the "
                     f"investigator over {', '.join(map(str, m.get('channels', [])))} (fluorescence values multiplied "
                     "by the inverse of the matrix; scatter channels unchanged).")
        else:
            s.append("Spectral spillover was compensated before gating with the spillover matrix stored in each FCS "
                     "file (the $SPILLOVER/SPILL keyword written at acquisition; fluorescence values multiplied by its "
                     "inverse, scatter channels unchanged).")
    tf = [o for o in ops if o["op"] == "set_transform"]
    if tf:
        s.append("Fluorescence channels were transformed before gating ("
                 + "; ".join(f"{o['channel']}: {o.get('kind', 'asinh')}"
                             + (f", cofactor {_num(o.get('cofactor'))}" if o.get("kind", "asinh") == "asinh" else "")
                             for o in tf) + ").")
    gates, gates2d = {}, {}
    for o in ops:                      # the last definition of each gate is the one in force
        if o["op"] == "gate":
            gates[o["name"]] = o
            gates2d.pop(o["name"], None)
        elif o["op"] == "gate_2d":
            gates2d[o["name"]] = o
            gates.pop(o["name"], None)
        elif o["op"] == "remove":
            gates.pop(o["name"], None)
            gates2d.pop(o["name"], None)
    if gates2d:
        parts = []
        for name, o in gates2d.items():
            if o.get("density") is not None:
                parent = "all events" if o["parent"] == "root" else o["parent"]
                parts.append(f"{name} ({_density_text(o['density'])} on {o['x']} versus {o['y']}, within {parent})")
                continue
            kind = next((k for k in ("polygon", "rectangle", "ellipse") if o.get(k) is not None), "polygon")
            v = o.get(kind)
            if v is None:
                continue
            per = isinstance(v, dict) and not (kind == "ellipse" and "center" in v)
            if kind == "polygon" and not per:
                shape = f"a {len(v)}-vertex polygon"
            else:
                shape = f"{'an' if kind == 'ellipse' else 'a'} {kind}"
            parent = "all events" if o["parent"] == "root" else o["parent"]
            parts.append(f"{name} ({shape} on {o['x']} versus {o['y']}"
                         + (", drawn per sample" if per else "") + f", within {parent})")
        s.append("Populations that separate only in two dimensions were gated on bivariate plots (coordinates on the "
                 "gating scale; vertices stored with the analysis): " + "; ".join(parts) + ".")
    if gates:
        tf_of = {}
        for o in tf:
            k = o.get("kind", "asinh")
            tf_of[o["channel"]] = (None if k in (None, "none", "linear") else
                                   f"asinh (cofactor {_num(o.get('cofactor'))})" if k == "asinh" else str(k))
        parts = []
        for name, o in gates.items():
            rules = " and ".join(f"{r['channel']} {r.get('op', '>')} "
                                 + _rule_thr(r, _cut_for(cuts, name, r["channel"]), tf_of.get(r["channel"]))
                                 for r in o["rules"])
            parent = "all events" if o["parent"] == "root" else o["parent"]
            parts.append(f"{name} ({rules}, within {parent})")
        s.append("Populations were defined by sequential threshold gates, each placed after inspecting the "
                 "channel's density within the parent population in every sample: " + "; ".join(parts) + ".")
    combos = [o for o in ops if o["op"] == "combine"]
    if combos:
        s.append("Derived populations: " + "; ".join(
            f"{o['name']} = {' + '.join(_pop(x) for x in o['include'])}"
            + (f" minus {' + '.join(_pop(x) for x in o['exclude'])}" if o.get("exclude") else "")
            for o in combos) + ".")
    clus = [o for o in ops if o["op"] == "cluster"]
    if clus:
        s.append("Gaussian-mixture clustering was used to inspect structure ("
                 + "; ".join(f"{o['k']} components on {', '.join(o['channels'])} within {o['parent']}" for o in clus) + ").")
    mets = [o for o in ops if o["op"] == "metric"]
    if mets:
        s.append("Reported frequencies: " + "; ".join(
            f"{o['name']} = {_join(o['numerator'])} as % of {_join(o['denominator'])}" for o in mets) + ".")
    gr = [r for r in reviews if r["request"]["kind"] == "gates" and r.get("response")]
    if gr:
        last = gr[-1]["response"]
        if last.get("decision") == "approve" and len(gr) == 1:
            s.append("All gates were reviewed and approved by the investigator before results were reported.")
        else:
            chs = [c for r in gr for c in (r["response"].get("changes") or [])]
            n_poly = sum(1 for c in chs if c.get("polygon") is not None)
            n_ch = len(chs) - n_poly
            s.append(f"Gates were reviewed by the investigator ({len(gr)} review round{'s' * (len(gr) > 1)}"
                     + (f"; {n_ch} threshold{'s' * (n_ch != 1)} moved" if n_ch else "")
                     + (f"; {n_poly} 2-D gate{'s' * (n_poly != 1)} redrawn" if n_poly else "")
                     + "); the " + ("gates" if n_poly else "thresholds") + " above are the final ones.")
    return " ".join(s)


def _pop(x):
    return "all events" if x == "root" else x


def _join(x):
    return " + ".join(x) if isinstance(x, list) else str(x)


# ------------------------------------------------------------------- ELISA
def elisa_text(plates):
    if not plates:
        return ""
    lo, hi = elisa_mod.RECOVERY_OK
    names = ", ".join(sorted(plates))
    units = {p.get("units") for p in plates.values() if p.get("units")}
    dil = set()
    for p in plates.values():
        d = p.get("dilution")
        for v in (d.values() if isinstance(d, dict) else [d]):
            if isinstance(v, (int, float)) and v != 1:
                dil.add(v)
    dil = sorted(dil)
    return (f"Absorbance data ({len(plates)} plate{'s' * (len(plates) > 1)}: {names}) had the mean of the blank wells "
            "subtracted and a four-parameter logistic (4PL) curve was fitted to the standards by non-linear least "
            "squares weighted by 1/y². "
            f"The quantifiable range was the span of standards that back-calculated to {lo:g}-{hi:g}% of their "
            f"nominal concentration with a predicted concentration CV of at most {elisa_mod.CONC_CV_MAX:g}%; "
            "samples whose signal fell outside it are reported as below the lower or above the upper limit of "
            "quantification rather than extrapolated. Replicate wells with CV above "
            f"{elisa_mod.CV_WARN:g}% and wells with OD at or above {elisa_mod.OD_SATURATED:g} were flagged"
            + (f". Sample concentrations were corrected for dilution ({', '.join(_num(d) for d in dil)}-fold)" if dil else "")
            + (f". Concentrations are in {', '.join(sorted(units))}." if units else "."))


# ------------------------------------------------------------------- scRNA
def scrna_text(rec, reviews, excluded, clustering="leiden"):
    """clustering: the algorithm the run used (leiden, or the louvain fallback; from its environment record)."""
    ops = rec.get("ops", [])
    s = []
    algo = "the Louvain algorithm (networkx; Leiden was not installed)" if clustering == "louvain" else \
        "the Leiden algorithm"
    load = next((o for o in ops if o["op"] == "load"), None)
    if load:
        s.append(f"Count matrices ({', '.join(Path(f).name for f in load.get('files', []))}) were analyzed with "
                 "Scanpy" + (f", with {load['sample_key']} as the sample (biological replicate)" if load.get("sample_key") else "") + ".")
    if any(o["op"] == "qc_summary" and o.get("doublets") for o in ops):
        s.append("Per-sample quality metrics were inspected and doublets were scored per sample with Scrublet.")
    f = next((o for o in reversed(ops) if o["op"] == "filter"), None)
    if f:
        crit = []
        if f.get("min_genes") is not None:
            crit.append(f"at least {f['min_genes']} detected genes")
        if f.get("max_genes") is not None:
            crit.append(f"at most {f['max_genes']} genes")
        if f.get("min_counts") is not None:
            crit.append(f"at least {f['min_counts']} counts")
        if f.get("max_counts") is not None:
            crit.append(f"at most {f['max_counts']} counts")
        if f.get("max_pct_mito") is not None:
            crit.append(f"at most {_num(f['max_pct_mito'])}% mitochondrial counts")
        s.append("Cells were kept with " + ", ".join(crit or ["the default criteria"])
                 + ("; predicted doublets were removed" if f.get("remove_doublets") else "")
                 + f"; genes detected in fewer than {f.get('min_cells_per_gene', 3)} cells were removed"
                 + (f"; samples {', '.join(f['drop_samples'])} were dropped" if f.get("drop_samples") else "") + ".")
    p = next((o for o in reversed(ops) if o["op"] == "process"), None)
    if p:
        s.append(f"Counts were normalized to 10,000 per cell and log-transformed; the {p.get('n_hvg', 2000)} most "
                 "highly variable genes (Seurat method)"
                 + (f" were batch-corrected with ComBat ({p['batch_key']}) and" if p.get("batch_key") else " were")
                 + f" reduced to {p.get('n_pcs', 30)} principal components; a {p.get('n_neighbors', 15)}-nearest-"
                 f"neighbour graph was clustered with {algo} (resolution {_num(p.get('resolution', 1.0))}).")
    if any(o["op"] == "markers" for o in ops):
        s.append("Cluster marker genes were ranked with the Wilcoxon rank-sum test against all other cells.")
    sub = [o for o in ops if o["op"] == "subcluster"]
    if sub:
        s.append("Clusters holding cells of different types were re-clustered within their own cells ("
                 + ("Louvain" if clustering == "louvain" else "Leiden")
                 + f", resolution {_num(sub[-1].get('resolution', 0.5))}).")
    a = next((o for o in reversed(ops) if o["op"] == "annotate"), None)
    if a:
        how = ("by marker-gene set scores" if a.get("marker_sets") else
               "from their marker genes, starting from the cell type each cluster scored best for against a "
               "built-in reference of canonical markers of major cell types" if a.get("accept_suggested") else
               "from their marker genes" if a.get("mapping") else
               f"from the {a['obs_column']} column" if a.get("obs_column") else "")
        s.append(f"Clusters were annotated {how}.".replace("  ", " "))
        if a.get("accept_suggested") or a.get("mapping"):
            s.append("Names were checked against lineage markers (an immune name required PTPRC, epithelial, "
                     "endothelial, mural and neuronal names their lineage's markers, and glutamatergic and GABAergic "
                     "names agreement with those markers), and broad types were refined to subtypes by curated marker "
                     "panels (endothelial, mural, lymphoid, myeloid, neural, kidney, airway and intestinal families).")
    if any(o["op"] == "cnv_report" for o in ops):
        s.append("Copy-number changes were inferred from expression (inferCNV-style): genes were placed on chromosome "
                 "arms (GRCh38, Ensembl 110), and for each cluster's cells from one sample the median expression shift "
                 "of each arm on commonly expressed genes was compared with every group of normal reference cells "
                 "(immune, endothelial, mural and fibroblast clusters, and cells from normal samples); clusters from "
                 "tumour samples with several changed arms were called malignant.")
    ct = next((o for o in reversed(ops) if o["op"] == "run_celltypist"), None)
    if ct:
        try:
            from .assays.scrna_celltypist import model_info, training_note
            _, info = model_info(ct["model"])
            s.append(f"CellTypist (celltypist 1.7.1) with the {ct['model']} model ({info.get('version')}, "
                     f"{info.get('date')}; trained on {training_note(info)}) predicted a label per cell; its vote per "
                     "cluster was used as evidence beside the marker scores, not as the label.")
        except Exception:  # noqa: BLE001
            s.append(f"CellTypist with the {ct['model']} model predicted a label per cell, used as evidence beside "
                     "the marker scores.")
    lr = [r for r in reviews if r["request"]["kind"] == "labels" and r.get("response")]
    if lr:
        n = sum(len(r["response"].get("labels") or {}) for r in lr)
        s.append("Cell-type labels were reviewed by the investigator"
                 + (f", who renamed {n} cluster label{'s' * (n != 1)}" if n else " and approved") + ".")
    de = [o for o in ops if o["op"] in ("pseudobulk_de", "de")]
    if de:
        meth = {o.get("method", "moderated_t") for o in de}
        names = {"moderated_t": "a limma-trend moderated t-test on log-CPM", "nb_glm": "a negative-binomial GLM",
                 "welch": "Welch's t-test"}
        s.append("Differential expression used pseudobulk counts summed per sample and cell type (samples as "
                 "replicates), tested with " + " or ".join(names.get(m, m) for m in sorted(meth))
                 + ", with Benjamini-Hochberg FDR.")
    if any(o["op"] == "composition" for o in ops):
        s.append("Cell-type proportions were compared between groups with samples as replicates.")
    return " ".join(s)


# --------------------------------------------------------------------- IHC
def ihc_text(rec, reviews, excluded):
    ops = rec.get("ops", [])
    s = []
    load = next((o for o in ops if o["op"] == "load"), None)
    if load:
        s.append(f"{len(load.get('files', []))} images"
                 + (f" ({_num(load['pixel_size_um'])} µm per pixel)" if load.get("pixel_size_um") else "")
                 + " were analyzed; stains were separated by color deconvolution (hematoxylin-DAB).")
    if any(o["op"] == "qc" for o in ops):
        s.append("Images were checked for focus, tissue coverage and saturation, and failing images were excluded.")
    seg = next((o for o in reversed(ops) if o["op"] == "segment"), None)
    if seg:
        m = seg.get("method", "skimage")
        ch = {"od": "total optical density", "hematoxylin": "hematoxylin", "h": "hematoxylin"}.get(
            str(seg.get("channel") or "hematoxylin").lower(), str(seg.get("channel")))
        how = {"skimage": f"an Otsu threshold on the {ch} image followed by a distance-transform watershed "
                          "to split touching nuclei",
               "cellpose": "Cellpose", "stardist": "StarDist"}.get(m, m)
        d = seg.get("nucleus_diameter_um") or ihc_mod.DEFAULT_DIAMETER_UM
        s.append(f"Nuclei were segmented with {how} (expected diameter {_num(d)} µm).")
    pos = [o for o in ops if o["op"] in ("positive_cells", "positive")]
    for o in pos:
        th = o.get("threshold", "auto")
        if o.get("objects") == "marker":
            from .assays import ihc_marker as mk
            ch = str(o.get("marker_channel", "DAB")).upper()
            low = str(th).strip().lower()
            if low.startswith(("auto", "otsu", "recommended")):
                th_txt = ("a threshold set once for all images (isodata on the log peak optical density of all "
                          "candidate cells)")
            elif low == "valley":
                th_txt = "the density valley of the log peak optical densities of all candidate cells"
            else:
                try:
                    th_txt = f"a peak optical density of {_num(float(th))}"
                except (TypeError, ValueError):
                    th_txt = f"the per-image thresholds {th}"
            s.append(f"{o.get('name') or 'Positive'} cells were detected directly in the {ch} image: {ch} at least "
                     f"{mk.MARGIN_OD:g} OD above the surrounding tissue, opened ({mk.OPEN_UM:g} µm) to remove "
                     f"processes and granules, touching cells split by a distance-transform watershed, profiles "
                     f"of at least {_num(o.get('min_area_um2') or mk.MIN_AREA_UM2)} µm² kept. A cell was positive "
                     f"when its peak {ch} optical density exceeded {th_txt} and was at least "
                     f"{mk.MIN_CONTRAST:g}-fold the surrounding tissue level; cells touching the bottom or right "
                     "image edge were not counted (unbiased counting frame), and densities are per mm² of tissue.")
            continue
        if isinstance(th, str) and th.startswith("auto"):
            th_txt = (f"an automatic (Otsu) threshold, not below {ihc_mod.POS_FLOOR_OD:g} OD"
                      + (", set once for all images" if th == "auto_batch" else ", set per image"))
        else:
            th_txt = f"an optical density of {_num(th)}"
        s.append(f"A nucleus was called {o.get('name') or 'positive'} when its {o.get('measure', 'mean')} "
                 f"{str(o.get('marker_channel', 'DAB')).upper()} optical density exceeded {th_txt}.")
    if any(o["op"] in ("stained_area",) for o in ops):
        s.append("Stained area was the fraction of tissue pixels above the stain threshold.")
    summ = next((o for o in reversed(ops) if o["op"] == "summarize"), None)
    if summ:
        g = summ.get("group_by") or "sample"
        s.append(f"Values were summarized per {g}, pooling its images"
                 + (" (images of one sample are not replicates)." if g == "sample" else "."))
        remap = next((o for o in reversed(ops) if o["op"] == "summarize"
                      and (o.get("sample_pattern") or o.get("sample_map"))), None)
        if remap:
            s.append("Images were assigned to samples " + (f"from their file names (pattern {remap['sample_pattern']})"
                                                           if remap.get("sample_pattern") else "by a sample map") + ".")
        if any(o["op"] == "count_objects" for o in ops):
            s.append("Counted objects were pooled over each sample's images: density = all objects / all analysed "
                     "area (not a mean of image densities), with object sizes summarized over all its objects.")
    return " ".join(s)


def _flatfield_applied(run):
    """{batch: {images, method, automatic}} for each flat-field correction the run applied (its artifacts)."""
    arts = _read(run, "artifacts.json", []) or []
    out = {}
    for a in (arts.values() if isinstance(arts, dict) else arts):
        aid = (a or {}).get("id", "")
        if aid.startswith("ihc/flatfield/") and aid.endswith("/range_pct"):
            prov = a.get("provenance") or {}
            out.setdefault(aid.split("/")[2], {"images": prov.get("images"), "method": prov.get("method"),
                                               "automatic": prov.get("automatic")})
    return out


def _id_part(x):
    from .artifacts import clean_id_part
    return clean_id_part(str(x))


def _cut_for(cuts, gate, channel):
    """The stored control cut-off of a gate's rule: by channel, else the gate's only one (the recipe keeps the
    channel as typed, e.g. a stain name, the artifact id the detector)."""
    hit = cuts.get((_id_part(gate), _id_part(channel)))
    if hit is None:
        mine = [v for (g, _), v in cuts.items() if g == _id_part(gate)]
        hit = mine[0] if len(mine) == 1 else None
    return hit


def _flow_cuts(run):
    """{(gate, channel id part): {"gating", "raw"}}: the control-tube cut-offs the run stored."""
    arts = _read(run, "artifacts.json", []) or []
    out = {}
    for a in (arts.values() if isinstance(arts, dict) else arts):
        m = re.match(r"^flow/gate/([^/]+)/([^/]+)/control_cut(_raw)?$", (a or {}).get("id", ""))
        if m and isinstance(a.get("value"), (int, float)):
            out.setdefault((m.group(1), m.group(2)), {})["raw" if m.group(3) else "gating"] = a["value"]
    return out


# --------------------------------------------------------------- assembly
def _stats_text(run):
    arts = _read(run, "artifacts.json", {}) or {}
    items = arts.values() if isinstance(arts, dict) else arts
    tests = set()
    for a in items:
        prov = (a or {}).get("provenance") or {}
        if prov.get("tool") == "compare_groups":
            tests.add(prov.get("test") or prov.get("design") or "group comparison")
    if not tests:
        return ""
    return ("Groups were compared with tests fixed by the design (" + ", ".join(sorted(tests)) + "), with "
            "animals, donors or wells as replicates, and effect sizes with 95% confidence intervals.")


def _clustering(env_rec, run):
    """leiden or louvain: the clustering the run used (its environment record, else the stored provenance)."""
    from . import environment as env_mod
    bu = (env_rec or {}).get("backends_used") or env_mod.backends_from_artifacts(run)
    v = env_mod._value(bu.get("scrna.clustering")) if bu.get("scrna.clustering") else None
    return str(v or "leiden").split(" ")[0].lower()


def software_text(env_rec, soft):
    """The software sentence: versions from the run's environment.json (recorded when it ran), never the live
    environment; a run made before records existed says its versions are the ones installed when the text was written."""
    if env_rec and env_rec.get("installed"):
        inst = env_rec["installed"]
        b = env_rec.get("benchanalyst") or {}
        inst = {**({"benchanalyst": b["version"]} if b.get("version") else {}), **inst}
        vers = [f"{p} {inst[p]}" for p in soft if inst.get(p)]
        py = env_rec.get("python") or {}
        lk = (env_rec.get("lock") or {}).get("sha256")
        out = (" Software (versions recorded when the analysis ran): " + ", ".join(vers)
               + (f"; BioAnalyst commit {b['commit'][:12]}" if b.get("commit") else "")
               + (f"; Python {py.get('version')}" if py.get("version") else "") + ".")
        if lk:
            out += (f" The Python environment was installed from a uv lock file (uv.lock sha256 {lk[:16]}…; the "
                    + ("installed packages matched it" if env_rec.get("matches_lock") else
                       "installed packages did not all match it") + ") and can be rebuilt with uv sync --frozen.")
        return out
    vers = [f"{p} {version(p)}" for p in soft if version(p)]
    return (" Software (versions at the time this text was written; the analysis recorded none): " + ", ".join(vers)
            + "." if vers else "")


def methods_markdown(run_dir):
    run = Path(run_dir)
    meta = _read(run, "meta.json", {}) or {}
    rec = _read(run, "recipe.json", {}) or {}
    reviews = _read(run, "reviews.json", []) or []
    env_rec = _read(run, "environment.json")           # the environment it ran in (environment.py)
    excluded = rec.get("excluded") or {}
    assays = rec.get("assays") or {}
    used, paras = set(), []
    if rec.get("flow"):
        used.add("flow")
        paras.append(("Flow cytometry", "FCS files were read with FlowIO and analyzed in BioAnalyst. "
                      + flow_text(rec["flow"], reviews, excluded, _flow_cuts(run))))
    if rec.get("plates"):
        used.add("elisa")
        paras.append(("ELISA", elisa_text(rec["plates"])))
    if assays.get("scrna"):
        used.add("scrna")
        paras.append(("Single-cell RNA-seq", scrna_text(assays["scrna"], reviews, excluded,
                                                       clustering=_clustering(env_rec, run))))
    fluor = False
    if assays.get("ihc"):
        used.add("ihc")
        ops = assays["ihc"].get("ops", [])
        fl_txt = ihc_mod.fluorescence_methods_text(ops) if any(
            o["op"] in ("cell_intensities", "positive_combinations", "colocalization", "translocation")
            for o in ops) else ""
        extra = ihc_mod.image_extra_methods_text(ops, _flatfield_applied(run), reviews)
        extra = " ".join(x for x in (extra, ihc_objects.objects_methods_text(ops)) if x)
        if fl_txt:
            fluor = True
            summ = ihc_text({"ops": [o for o in ops if o["op"] == "summarize"]}, reviews, excluded)
            paras.append(("Immunofluorescence", " ".join(x for x in (fl_txt, extra, summ) if x).strip()))
        else:
            paras.append(("Immunohistochemistry", " ".join(x for x in (ihc_text(assays["ihc"], reviews, excluded), extra)
                                                          if x).strip()))
    if assays.get("ihc3d"):
        from .assays import ihc3d as ihc3d_mod
        used.add("ihc3d")
        paras.append(("3-D image analysis", ihc3d_mod.methods_text(assays["ihc3d"])))
    if assays.get("calcium"):                                       # calcium imaging
        from .assays import calcium as calcium_mod
        used.add("calcium")
        paras.append(("Calcium imaging", calcium_mod.methods_text(assays["calcium"])))
    if assays.get("westernblot"):
        used.add("westernblot")
        paras.append(("Western blot", wb_mod.methods_text(assays["westernblot"])))
    if assays.get("bulkrna"):
        from .assays import bulkrna as bulk_mod
        used.add("bulkrna")
        paras.append(("Bulk RNA-seq", bulk_mod.methods_text(assays["bulkrna"])))
    if assays.get("proteomics"):
        from .assays import proteomics as prot_mod
        used.add("proteomics")
        paras.append(("Proteomics", prot_mod.methods_text(assays["proteomics"])))
    if assays.get("gel"):                              # DNA gels
        from .assays import gel as gel_mod
        used.add("gel")
        paras.append(("DNA gel electrophoresis", gel_mod.methods_text(assays["gel"])))
    if assays.get("platereader"):
        used.add("platereader")
        paras.append(("Plate-reader assays", platereader_mod.methods_text(assays["platereader"])))
    if assays.get("qpcr"):
        used.add("qpcr")
        paras.append(("Quantitative PCR", qpcr_mod.methods_text(assays["qpcr"])))
    if assays.get("multiplex"):                      # multiplex immunoassays (assays/multiplex.py)
        from .assays import multiplex as mx_mod
        used.add("multiplex")
        PACKAGES.setdefault("multiplex", ["numpy", "scipy", "pandas"])
        REFERENCES.update(mx_mod.REFERENCES)
        paras.append(("Multiplex immunoassays", mx_mod.methods_text(assays["multiplex"])))
    surv_refs = []                                                 # survival / tumour growth (begin)
    if assays.get("survival"):
        from .assays import survival as surv_mod
        used.add("survival")
        txt, surv_refs = surv_mod.methods_text(assays["survival"])
        REFERENCES.update(surv_mod.REFERENCES)
        paras.append(("Survival and tumour growth", txt))             # survival / tumour growth (end)
    if rec.get("custom_steps"):
        paras.append(("Custom analysis steps (not validated)", custom_text(rec["custom_steps"])))
    st_txt = _stats_text(run)
    if st_txt:
        used.add("stats")
        paras.append(("Statistics", st_txt))
    if excluded:
        paras.append(("Exclusions", "Samples excluded from the reported results: "
                      + "; ".join(f"{k} ({v})" for k, v in excluded.items()) + "."))
    # who decided each step (whodecides.py): only for analyses that record it (built or decided by hand, handed over,
    # or a version the scientist changed); other runs' methods are as they were
    from . import whodecides as wd
    who = wd.decisions_text(run)
    if who:
        paras.append(("Who decided", who))
    from .settings import BY_KEY
    pins = {k: v for k, v in (meta.get("settings") or {}).items() if BY_KEY.get(k) and BY_KEY[k].tool}
    model = meta.get("model")
    soft = ["benchanalyst"] + sorted({p for u in used for p in PACKAGES.get(u, [])})
    if who:
        chose = ("; each step was chosen by the scientist" + (f" or by a locally served language model ({model})"
                                                               if model else "")
                 + ", as stated under Who decided, and BioAnalyst's tools computed every reported value")
    else:
        chose = (f"; a locally served language model ({model}) chose the analysis steps and parameters through "
                 "BioAnalyst's tools, which computed every reported value" if model else "")
    tail = ("The analysis was run with BioAnalyst on the laboratory's own computer"
            + chose
            + ". Each reported number is linked to the stored result it came from, and the analysis can be "
            "re-run without the model from its recorded steps (reproduce.py)."
            + (" Parameters fixed by the investigator: " + ", ".join(f"{k} = {v}" for k, v in pins.items()) + "." if pins else "")
            + software_text(env_rec, soft))
    paras.append(("Software and reproducibility", tail))
    refs = []
    if "flow" in used:
        refs.append("flowkit")
    if "scrna" in used:
        refs += ["scanpy", "louvain" if _clustering(env_rec, run) == "louvain" else "leiden"]
        sc_ops = assays["scrna"].get("ops", [])
        if any(o["op"] == "qc_summary" and o.get("doublets") for o in sc_ops):
            refs.append("scrublet")
        if any(o["op"] == "process" and o.get("batch_key") for o in sc_ops):
            refs.append("combat")
        if any(o["op"] == "run_celltypist" for o in sc_ops):
            refs.append("celltypist")
        if any(o["op"] in ("pseudobulk_de", "de") and o.get("method", "moderated_t") == "moderated_t" for o in sc_ops):
            refs.append("limma")
    if "ihc" in used:
        ihc_ops = assays["ihc"].get("ops", [])
        refs += ["skimage"] if fluor else ["skimage", "deconv"]
        m = {o.get("method") for o in ihc_ops if o["op"] == "segment"}
        refs += [x for x in ("cellpose", "stardist") if x in m]
        co = [o for o in ihc_ops if o["op"] == "colocalization"]
        if co:
            refs.append("manders")
            if any(str(o.get("threshold", "costes")).lower() == "costes" for o in co):
                refs.append("costes")
        if any(o["op"] == "zprime" for o in ihc_ops):
            refs.append("zprime")
    if "ihc3d" in used and "skimage" not in refs:
        refs.append("skimage")
    if "westernblot" in used and "skimage" not in refs:
        refs.append("skimage")
    for om in ("bulkrna", "proteomics"):          # bulk RNA-seq / proteomics references, from the recorded steps
        if om not in used:
            continue
        o_ops = assays[om].get("ops", [])
        de = [o for o in o_ops if o["op"] == "de"]
        if om == "bulkrna":
            if any(o["op"] == "filter" for o in o_ops):
                refs.append("filterbyexpr")
            if any(o["op"] == "normalize" and o.get("method", "tmm") == "tmm" for o in o_ops) or de:
                refs.append("tmm")
            if any(o.get("method", "voom") == "voom" for o in de):
                refs.append("voom")
            if any(o.get("method") == "edger_ql" for o in de):
                refs.append("edger_ql")
            if any(o.get("method") == "nb_glm" for o in de) or any(o["op"] == "normalize" and
                                                                   o.get("method") == "median_ratio" for o in o_ops):
                refs.append("deseq2")
        else:
            ld = next((o for o in o_ops if o["op"] == "load"), {})
            if "lfq" in str(ld.get("quantity") or "lfq").lower():
                refs.append("maxlfq")
            if any(o["op"] == "impute" and o.get("method") == "downshift" for o in o_ops):
                refs.append("perseus")
        if de:
            refs += [r for r in ("limma", "smyth", "bh") if r not in refs]
        if any(o["op"] == "genesets" and o.get("method", "gsea") == "gsea" for o in o_ops) and "gsea" not in refs:
            refs.append("gsea")
    if "gel" in used:                                  # DNA gels: the fit method named in the methods
        gmeth = {o.get("method") or "pchip" for o in assays["gel"].get("ops", []) if o["op"] == "ladder"}
        refs += [r for r, m in (("pchip", "pchip"), ("southern", "southern"), ("elder_southern", "southern"))
                 if m in gmeth and r not in refs]
    if "calcium" in used:                                           # calcium imaging
        cops = assays["calcium"].get("ops", [])
        refs += [r for r in ("skimage",) if r not in refs]
        if any(o["op"] == "motion_correct" for o in cops):
            refs.append("guizar")
        if any(o["op"] == "detect_rois" and o.get("method", "correlation") == "correlation" for o in cops):
            refs.append("smith_hausser")
        if any(o["op"] == "detect_rois" and o.get("method") == "cellpose" for o in cops):
            refs += [r for r in ("cellpose", "cellpose_sam") if r not in refs]
        if any(o["op"] == "stimulus" and o.get("test") in ("auto", "wilcoxon") for o in cops):
            refs.append("bh")
    if "qpcr" in used:
        rel = [o for o in assays["qpcr"].get("ops", []) if o["op"] == "relative_expression"]
        refs.append("livak")
        if any(o.get("method") in ("pfaffl", "auto") for o in rel):
            refs.append("pfaffl")
        qops = assays["qpcr"].get("ops", [])
        if any(len(o.get("reference_genes") or []) > 1 for o in rel) or any(o["op"] == "reference_stability"
                                                                            for o in qops):
            refs.append("vandesompele")
            refs.append("andersen")
        if any(o.get("method") == "qbase" for o in rel) or any(o["op"] == "load" and o.get("irc_samples")
                                                               for o in qops):
            refs.append("hellemans")
        refs.append("miqe")
    if "multiplex" in used:
        refs += ["gottschalk", "findlay"]
    refs += [r for r in surv_refs if r not in refs]               # survival / tumour growth
    out = ["# Methods", "",
           "_Written by BioAnalyst from the recorded analysis steps; edit into your own words. Every parameter "
           "below is the value that was used._", ""]
    for head, text in paras:
        if text:
            out += [f"**{head}.** {text}", ""]
    if refs:
        out += ["## References", ""] + [f"{i}. {REFERENCES[r]}" for i, r in enumerate(refs, 1)] + [""]
    return "\n".join(out)


def write_methods(run_dir):
    text = methods_markdown(run_dir)
    (Path(run_dir) / "METHODS.md").write_text(text)
    return text


def steps(run_dir):
    """The analysis as numbered, plain steps (for a workflow's instructions)."""
    rec = _read(run_dir, "recipe.json", {}) or {}
    out = []
    for o in (rec.get("flow") or {}).get("ops", []):
        if o["op"] == "declare_panel":
            out.append("Declare the panel: " + ", ".join(f"{k} = {v}" for k, v in o["panel"].items()))
        elif o["op"] == "set_transform":
            out.append(f"Transform {o['channel']} ({o.get('kind', 'asinh')}, cofactor {o.get('cofactor')})")
        elif o["op"] == "gate":
            out.append(f"Gate {o['name']} inside {o['parent']}: " + " and ".join(
                f"{r['channel']} {r.get('op', '>')} {_rule_thr(r)}" for r in o["rules"]))
        elif o["op"] == "compensate":
            out.append("Compensate spillover with " + ("each file's own spillover matrix" if o.get("matrix", "file") == "file"
                                                       else "the matrix given for the experiment"))
        elif o["op"] == "gate_2d":
            shape = next((k for k in ("density", "polygon", "rectangle", "ellipse") if o.get(k) is not None), "polygon")
            per = shape != "density" and isinstance(o.get(shape), dict) and not ({"center", "axes"} & set(o.get(shape) or {}))
            out.append(f"Gate {o['name']} inside {o['parent']}: {shape} on {o['x']} vs {o['y']}"
                       + (" (drawn per sample)" if per else ""))
        elif o["op"] == "combine":
            out.append(f"Define {o['name']} = {' + '.join(o['include'])}"
                       + (f" minus {' + '.join(o['exclude'])}" if o.get("exclude") else ""))
        elif o["op"] == "metric":
            out.append(f"Metric {o['name']} = {_join(o['numerator'])} as % of {_join(o['denominator'])}")
    for name, p in (rec.get("plates") or {}).items():
        out.append(f"ELISA plate {name}: 4PL fit of the standards, dilution {p.get('dilution')}, units {p.get('units')}")
    for assay, rr in (rec.get("assays") or {}).items():
        for o in rr.get("ops", []):
            args = {k: v for k, v in o.items() if k not in ("op", "files", "images", "samples") and v not in (None, [], {})}
            out.append(f"{assay} {o['op']}" + (f": {json.dumps(args, default=str)[:300]}" if args else ""))
    for s in rec.get("custom_steps") or []:
        ins = ", ".join(i.get("name", "") for i in s.get("inputs") or [])
        out.append(f"Custom step {s.get('name')} (not validated; its code is kept with the step): "
                   f"{s.get('purpose') or ''}" + (f" Inputs: {ins}." if ins else ""))
    return out


def custom_text(steps):
    """The methods sentence of custom analysis steps (custom_step.py): what each computed, and that it is not a
    validated method."""
    if not steps:
        return ""
    parts = []
    for s in steps:
        sha = ((s.get("custom") or {}).get("sha256") or "")[:12]
        parts.append(f"{s.get('name')} ({(s.get('purpose') or '').rstrip('.')}; code sha256 {sha}…, "
                     f"{s.get('reviewed') or 'review not recorded'})")
    ext = {}
    for s in steps:                       # extra packages the scientist approved for them (extensions.py)
        dists = {d["name"]: d for d in (s.get("extensions") or {}).get("dists") or []}
        for e in (s.get("extensions") or {}).get("approved") or []:
            ext[e["name"]] = (e, dists.get(e["name"]) or {})
    extra = ""
    if ext:
        extra = (" Extra packages approved by the scientist for these steps were installed from PyPI at exact versions "
                 "into a separate extensions environment (not BioAnalyst's own) that only custom steps import: "
                 + ", ".join(f"{n} {e['version']}" + (f" ({e['license']}" if e.get("license") else " (")
                             + (f"{'; ' if e.get('license') else ''}RECORD sha256 {d['sha256'][:12]}…)" if d.get("sha256")
                                else (")" if e.get("license") else "licence not recorded)"))
                             for n, (e, d) in ext.items()) + "; reproduce.py rebuilds the same set from these pins.")
    return ("Quantities no BioAnalyst tool covers were computed by custom analysis steps: short Python functions "
            "written during the analysis, run in a sandbox (no network, no other programs, no writes outside the "
            "step's folder) with " + ", ".join(f"{k} {v}" for k, v in (steps[-1].get("packages") or {}).items() if v)
            + ". They are not validated methods; their code is stored with every value they produced and is re-run by "
            "reproduce.py. Steps: " + "; ".join(parts) + "." + extra)
