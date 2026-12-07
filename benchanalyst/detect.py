"""What is in a folder: the assay of each data file from its contents, and a draft experiment sheet.

File extensions say little (a CSV can be a qPCR export, a plate grid, a plate map or a sample sheet; a TIFF can be
an IHC slide, an immunofluorescence stack or a western blot), so each file is opened just enough to tell:

- FCS: header only ($PnN/$PnS, event count, cytometer) -> flow, with the panel and sample names
- h5ad / h5 / loom / mtx: obs columns and shape only -> scRNA-seq, with the sample/donor column if one is found
- CSV / TSV / TXT: the header and first rows -> qPCR (Ct/Cq with target and sample columns, QuantStudio/CFX
  layouts), a 96/384-well grid (absorbance/luminescence), a plate map (labels in the grid), a long well table, or
  a sample sheet
- TIFF / PNG / JPG: header (channels, bit depth, OME) -> brightfield IHC, fluorescence (IF) or western blot (with the
  sheet's words, which decide a grey blot scan from a grey tissue image)
- Excel: listed with the advice to export CSV (no Excel reader is installed)

A folder's assay is the one its files and its sheet agree on, with a confidence (high: contents and sheet agree, or
the contents are unambiguous; medium: contents only; low: a guess) and the evidence for it, so the scientist can
confirm or correct it before an analysis starts.

    detect_folder(path) -> {"assay", "confidence", "evidence", "assays", "files", "samples", "panel", "issues",
                            "draft_sheet"}
"""

import re
from pathlib import Path

ASSAY_LABEL = {"flow": "Flow cytometry", "scrna": "Single-cell RNA-seq", "ihc": "IHC (brightfield)",
               "if": "Immunofluorescence", "westernblot": "Western blot", "elisa": "ELISA", "qpcr": "qPCR",
               "platereader": "Plate reader", "ihc3d": "IHC/IF 3-D (z-stacks)",
               "gel": "DNA gel (band sizing, genotyping)"}
ASSAY_LABEL.update({"bulkrna": "Bulk RNA-seq (count tables)", "proteomics": "Proteomics (search results)"})
ASSAY_LABEL["survival"] = "Survival / tumour growth"          # survival / tumour growth
ASSAY_LABEL["multiplex"] = "Multiplex immunoassay"            # multiplex immunoassays
SHEET_NAMES = ("experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "readme.md")
IMG = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".svs", ".ndpi"}
SC = {".h5ad", ".h5", ".loom", ".mtx"}
TAB = {".csv", ".tsv", ".txt"}
WELL_RE = re.compile(r"^[A-Pa-p]\s*0?([1-9]|1[0-9]|2[0-4])$")
SHEET_WORDS = {
    "qpcr": ("qpcr", "rt-pcr", "ct value", " cq", "ddct", "δδct", "quantstudio", "cfx", "housekeeping", "primer"),
    "platereader": ("ic50", "ec50", "viability", "celltiter", "mtt", "resazurin", "cytotox", "bca", "bradford",
                    "luciferase", "reporter", "dose-response", "dose response"),
    "elisa": ("elisa", "od450", "standard curve", "capture antibody", "detection antibody", "cytokine"),
    "westernblot": ("western", "immunoblot", "blot", "loading control", "kda", "chemiluminescence", " ecl",
                    "gapdh", "densitometry", "sds-page"),
    "if": ("immunofluorescence", "dapi", "hoechst", "gfp", "rfp", "alexa", "fitc", "colocalization",
           "confocal", "fluorescen"),
    "ihc": ("ihc", "immunohistochem", "dab", "hematoxylin", "haematoxylin", "brightfield", "neun", "ki-67", "ki67"),
    "flow": ("flow cytometry", "facs", "gating", "fcs", "cytometer"),
    "scrna": ("single-cell", "scrna", "10x", "h5ad", "cell type", "clustering"),
    "multiplex": ("luminex", "xmap", "xponent", "magpix", "bio-plex", "bioplex", "multiplex", "legendplex",
                  "meso scale", "milliplex", "procartaplex", "bead-based", "bead based"),
    "survival": ("survival", "kaplan", "log-rank", "logrank", "hazard ratio", "tumour volume", "tumor volume",
                 "caliper", "xenograft", "humane endpoint", "tumour growth", "tumor growth", "syngeneic"),
}
# --- calcium imaging ---
ASSAY_LABEL["calcium"] = "Calcium imaging (time-lapse)"
SHEET_WORDS["calcium"] = ("calcium imaging", "gcamp", "fluo-4", "fluo4", "fura-2", "fura2", "cal-520", "δf/f", "df/f",
                          "two-photon", "2-photon", "calcium transient", "spontaneous activity", "neuropil", "jrgeco")
# --- end calcium imaging ---


def _sheet(folder):
    for p in sorted(Path(folder).iterdir()):
        if p.is_file() and p.name.lower() in SHEET_NAMES:
            return p
    return None


# ------------------------------------------------------------------ per file
def sniff_fcs(p):
    import flowio
    f = flowio.FlowData(str(p), only_text=True)
    pnn, pns = list(f.pnn_labels), [s or "" for s in f.pns_labels]
    return {"assay": "flow", "why": f"FCS file, {f.text.get('tot', '?')} events, {len(pnn)} channels",
            "sample": p.stem, "events": int(f.text.get("tot", 0) or 0),
            "panel": {n: s for n, s in zip(pnn, pns) if s}, "cytometer": f.text.get("cyt"), "channels": pnn}


def sniff_scrna(p):
    out = {"assay": "scrna", "why": f"{p.suffix} count matrix"}
    if p.suffix.lower() == ".h5ad":
        import anndata
        a = anndata.read_h5ad(p, backed="r")
        cols = list(a.obs.columns)
        key = next((c for c in cols if c.lower() in ("donor_id", "donor", "sample", "sample_id", "orig.ident",
                                                     "batch", "patient", "individual", "mouse", "animal")), None)
        out.update(why=f"AnnData: {a.n_obs:,} cells x {a.n_vars:,} genes; obs columns {cols[:8]}",
                   cells=int(a.n_obs), obs=cols, sample_key=key)
        if key:
            out["samples"] = sorted(map(str, a.obs[key].astype(str).unique()))[:50]
        if any(c.lower() in ("cell_type", "celltype", "cell_ontology_class") for c in cols):
            out["note"] = "the file already carries cell-type labels"
        a.file.close()
    return out


def _rows(p, n=60):
    from .tabular import rows
    return rows(p, limit=n)


def sniff_table(p):
    rows = _rows(p)
    from .assays import multiplex as mx            # multiplex immunoassay exports (xPONENT, Bio-Plex, MSD, long)
    if mx.detect_format(rows) or (p.suffix.lower() in (".xlsx", ".xlsm") and
                                  any(mx.detect_format(rs) for _, rs in mx._sheets(p))):
        got = mx.sniff(p)
        if got:
            return got
    flat = " ".join(" ".join(r) for r in rows[:40]).lower()
    header_idx = next((i for i, r in enumerate(rows) if any(c.strip().lower() in ("ct", "cq", "cт", "ct mean", "cq mean",
                                                                                  "target name", "target", "detector")
                                                           for c in r)), None)
    if header_idx is not None or "[results]" in flat or "quantstudio" in flat:
        hdr = [c.strip().lower() for c in rows[header_idx]] if header_idx is not None else []
        return {"assay": "qpcr", "why": "qPCR export (Ct/Cq column" + (" and target column" if any(
            k in hdr for k in ("target", "target name", "detector")) else "") + ")"}
    # a plate grid: a row of 1..12 (or 1..24) column numbers followed by rows labelled A..H (A..P)
    for i, r in enumerate(rows):
        nums = [c.strip() for c in r if c.strip()]
        if len(nums) >= 12 and all(n.isdigit() for n in nums[:12]) and [int(n) for n in nums[:12]] == list(range(1, 13)):
            body = [rr for rr in rows[i + 1:i + 17] if rr and re.match(r"^[A-Pa-p]$", rr[0].strip())]
            cells = [c.strip() for rr in body for c in rr[1:] if c.strip()]
            numeric = sum(_isnum(c) for c in cells)
            size = 384 if len(body) > 8 or len(nums) >= 24 else 96
            if cells and numeric / len(cells) > 0.8:
                return {"assay": "plate", "kind": "reads", "why": f"{size}-well plate of numbers ({len(body)} rows)"}
            if cells:
                labels = sorted({c for c in cells if not _isnum(c)})
                return {"assay": "plate", "kind": "map", "labels": labels[:60],
                        "why": f"{size}-well plate map ({len(labels)} distinct labels)"}
    hdr = [c.strip().lower() for c in rows[0]] if rows else []
    # survival / tumour growth (begin): animals with days and tumour sizes, or times with events
    from .assays.survival import table_hint
    sk = table_hint(rows[0]) if rows else None
    if sk:
        return {"assay": "survival", "kind": sk, "columns": hdr, "path": str(p),
                "why": ("tumour measurements (animal, day, length/width or volume)" if sk == "tumour"
                        else "survival table (time and event per subject)")}
    # survival / tumour growth (end)
    if "well" in hdr:
        return {"assay": "plate", "kind": "long", "why": "long table with a well column"}
    if hdr and any(h in hdr for h in ("sample", "sample_id", "animal", "mouse", "donor", "subject")) and \
            any(h in hdr for h in ("group", "condition", "treatment", "genotype", "timepoint", "sex")):
        return {"assay": "sheet", "why": "sample sheet (sample and condition columns)", "columns": hdr}
    if hdr and set(hdr) >= {"label", "conc"}:
        return {"assay": "plate", "kind": "standards", "why": "standard concentrations table"}
    return {"assay": None, "why": "table not recognized"}


def _isnum(s):
    try:
        float(s)
        return True
    except ValueError:
        return s.upper() in ("OVRFLW", "OVER", "NAN", "UNDETERMINED", "SAT")


def sniff_image(p):
    out = {"assay": "image", "why": f"{p.suffix} image"}
    if p.suffix.lower() in (".tif", ".tiff"):
        import tifffile
        with tifffile.TiffFile(p) as t:
            page = t.pages[0]
            shape, dtype, spp = t.series[0].shape, str(page.dtype), page.samplesperpixel
            ome = t.is_ome
            chans = 1 if spp == 3 and len(shape) == 3 and shape[-1] == 3 else (shape[0] if len(shape) == 3 else 1)
            rgb = spp == 3
        out.update(shape=list(shape), dtype=dtype, rgb=rgb, channels=int(chans), ome=bool(ome))
        if rgb and dtype == "uint8":
            out.update(kind="brightfield", why=f"RGB 8-bit TIFF {shape}")
        elif chans > 1 or ome:
            out.update(kind="fluorescence", why=f"{chans}-channel {'OME-' if ome else ''}TIFF ({dtype})")
        else:
            out.update(kind="gray", why=f"single-channel {dtype} TIFF {shape}")
    else:
        from PIL import Image
        with Image.open(p) as im:
            out.update(mode=im.mode, size=list(im.size), kind="brightfield" if im.mode in ("RGB", "RGBA") else "gray",
                       why=f"{p.suffix} {im.mode} {im.size[0]}x{im.size[1]}")
    stem = p.stem.lower()
    if re.search(r"[_\-. ](dapi|hoechst|gfp|rfp|fitc|tritc|cy3|cy5|af488|af555|af594|af647|mcherry)$", stem):
        out.update(kind="fluorescence", channel_file=True, why=out["why"] + "; channel named in the file name")
    from .assays.ihc3d import zstack_hint
    zh = zstack_hint(p)
    if zh:
        out.update(zstack=zh, why=out["why"] + ("; z-stack (several z planes)" if zh == "stack"
                                                else "; one z plane of a stack (named _z<n>)"))
    # --- calcium imaging: a time series (movie) ---
    from .assays.ihc3d import timeseries_hint
    th = timeseries_hint(p)
    if th:
        out.update(timeseries=th, why=out["why"] + ("; a movie (time axis)" if th == "movie"
                                                    else "; many pages without axes (a movie or a stack)"))
    # --- end calcium imaging ---
    return out


# bulk RNA-seq count tables and proteomics search outputs, recognized by content (assays/omics_detect.py)
OMICS_SUFFIXES = {".sf", ".tab", ".results", ".gtf", ".gff", ".gff3", ".gmt", ".parquet", ".counts", ".gz"}


def _omics(p):
    try:
        from .assays.omics_detect import sniff_format
        r = sniff_format(p)
    except Exception:  # noqa: BLE001 - an unreadable file is reported by the other sniffers
        return None
    if r is None:
        return None
    out = {"assay": r.get("assay"), "why": r["why"], "format": r.get("format")}
    for k in ("samples", "sample", "role", "quantity"):
        if r.get(k) is not None:
            out[k] = r[k]
    return out


def sniff(p):
    s = p.suffix.lower()
    om = _omics(p) if s in OMICS_SUFFIXES | TAB | {".h5"} else None
    if om is not None and om.get("format") != "matrix":
        return om
    try:
        if s == ".fcs":
            return sniff_fcs(p)
        if s in SC or p.name.lower().endswith(".mtx.gz"):
            return sniff_scrna(p)
        if s == ".rdml":
            return {"assay": "qpcr", "why": "RDML file (real-time PCR data markup)"}
        if s in TAB:
            out = sniff_table(p)
            if out.get("assay") is None and om is not None:     # a generic genes/proteins x samples matrix
                return om
            return out
        if s in IMG:
            return sniff_image(p)
        if s in (".xlsx", ".xlsm", ".xls"):
            out = sniff_table(p)
            if out:
                out["why"] = "Excel workbook: " + out.get("why", "")
            return out
    except Exception as e:  # noqa: BLE001 - an unreadable file is reported, not fatal
        return {"assay": None, "why": f"could not read: {type(e).__name__}: {str(e)[:120]}", "issue": "unreadable"}
    return None


# ------------------------------------------------------------------ per folder
def _sheet_votes(text):
    t = (text or "").lower()
    return {a: sum(1 for w in words if w in t) for a, words in SHEET_WORDS.items() if any(w in t for w in words)}


def detect_folder(folder, max_files=400):
    folder = Path(folder)
    sheet = _sheet(folder)
    sheet_text = sheet.read_text(errors="replace") if sheet else ""
    votes = _sheet_votes(sheet_text)
    files, issues = [], []
    for p in sorted(folder.iterdir())[:max_files]:
        if not p.is_file() or p.name.startswith(".") or p == sheet:
            continue
        r = sniff(p)
        if r is None:
            continue
        files.append({"name": p.name, **r})
        if r.get("issue"):
            issues.append(f"{p.name}: {r['why']}")
    # per-sample quantification folders (salmon/<sample>/quant.sf, kallisto/<sample>/abundance.tsv): bulk RNA-seq
    for sub in sorted(folder.iterdir())[:max_files]:
        if sub.is_dir() and not sub.name.startswith(".") and sub.name != "BenchAnalyst":
            for q in ("quant.sf", "abundance.tsv", "abundance.h5"):
                r = _omics(sub / q) if (sub / q).is_file() else None
                if r and r.get("assay"):
                    files.append({"name": f"{sub.name}/{q}", **r})
    kinds = {}
    for f in files:
        kinds.setdefault(f["assay"], []).append(f)
    evidence, assay, conf = [], None, "low"
    # the decision, most specific first
    from .assays.multiplex import sheet_says_legendplex
    if kinds.get("flow") and sheet_says_legendplex(sheet_text):    # LEGENDplex beads read on a flow cytometer
        for f in kinds["flow"]:
            f.update(assay="multiplex", format="legendplex", why=f["why"] + "; LEGENDplex beads (the sheet says)")
        kinds["multiplex"] = kinds.pop("flow")
    if kinds.get("multiplex"):
        assay, conf = "multiplex", "high"
        fm = sorted({f.get("format") for f in kinds["multiplex"]})
        evidence.append(f"{len(kinds['multiplex'])} multiplex file(s): " + ", ".join(
            {"xponent": "xPONENT output", "bioplex": "Bio-Plex export", "msd": "MSD export", "long": "long table",
             "legendplex": "LEGENDplex FCS"}.get(x, str(x)) for x in fm))
    elif kinds.get("qpcr"):
        assay, conf = "qpcr", "high"
        evidence.append(f"{len(kinds['qpcr'])} qPCR export(s)")
    elif kinds.get("flow"):
        assay, conf = "flow", "high"
        evidence.append(f"{len(kinds['flow'])} FCS file(s)")
    elif kinds.get("scrna"):
        assay, conf = "scrna", "high"
        evidence.append(f"{len(kinds['scrna'])} count matrix file(s)")
    elif kinds.get("bulkrna") or kinds.get("proteomics"):     # omics tables (assays/omics_detect.py)
        assay = "bulkrna" if len(kinds.get("bulkrna", [])) >= len(kinds.get("proteomics", [])) else "proteomics"
        fm = sorted({f.get("format") for f in kinds[assay]})
        conf = "medium" if fm == ["matrix"] else "high"
        evidence.append(f"{len(kinds[assay])} {'count table' if assay == 'bulkrna' else 'protein table'}(s): "
                        + kinds[assay][0]["why"])
    elif kinds.get("survival"):                                   # survival / tumour growth
        tum = sum(1 for f in kinds["survival"] if f.get("kind") == "tumour")
        assay, conf = "survival", "high" if (tum or votes.get("survival")) else "medium"
        evidence.append(f"{tum} tumour measurement table(s)" if tum else
                        f"{len(kinds['survival'])} survival table(s) (time and event per subject)")
    elif kinds.get("plate"):
        maps = [f for f in kinds["plate"] if f.get("kind") == "map"]
        labels = " ".join(" ".join(f.get("labels", [])) for f in maps).lower()
        pr = votes.get("platereader", 0) + sum(k in labels for k in ("vehicle", "dmso", "cmp", "compound", "@", "staurosporine"))
        el = votes.get("elisa", 0) + sum(k in labels for k in ("std", "blank", "standard"))
        assay = "platereader" if pr > el else "elisa"
        conf = "high" if (pr != el and max(pr, el) >= 2) else "medium"
        evidence.append(f"{len(kinds['plate'])} plate file(s)")
        if maps:
            evidence.append("plate-map labels: " + ", ".join(maps[0].get("labels", [])[:8]))
        evidence.append(f"sheet/plate-map words: plate reader {pr}, ELISA {el}")
    elif kinds.get("image"):
        imgs = kinds["image"]
        fl = sum(1 for f in imgs if f.get("kind") == "fluorescence")
        bf = sum(1 for f in imgs if f.get("kind") == "brightfield")
        gray = sum(1 for f in imgs if f.get("kind") == "gray")
        zs = [f for f in imgs if f.get("zstack")]
        from .assays.gel import gel_evidence           # DNA gels: the sheet's words, a DNA ladder named, file names
        gel_ev = gel_evidence(sheet_text, [f["name"] for f in imgs])
        # --- calcium imaging: movies (a time axis), a numbered series of frames, or many plain pages + the sheet ---
        from .assays.calcium import frame_series_hint
        mv = [f for f in imgs if f.get("timeseries") == "movie"]
        pg = [f for f in imgs if f.get("timeseries") == "pages"]
        fr = frame_series_hint([f["name"] for f in imgs])
        n_fr = sum(fr.values())
        ca = None
        if mv and len(mv) >= len(imgs) / 2:
            ca = ("high", f"{len(mv)} movie(s) with a time axis")
        elif fr and n_fr >= len(imgs) / 2 and (votes.get("calcium") or n_fr >= 50):
            ca = ("high" if votes.get("calcium") else "medium",
                  f"{n_fr} files named as frames of {len(fr)} movie(s) ({', '.join(list(fr)[:4])})")
        elif pg and len(pg) >= len(imgs) / 2 and votes.get("calcium"):
            ca = ("medium", f"{len(pg)} multi-page TIFF(s) without axes and a sheet about calcium imaging")
        # --- end calcium imaging ---
        if ca:
            assay, conf = "calcium", ca[0]
            evidence.append(ca[1])
        elif zs and len(zs) >= len(imgs) / 2:
            stacks = sum(1 for f in zs if f["zstack"] == "stack")
            assay, conf = "ihc3d", "high" if stacks else "medium"
            evidence.append(f"{stacks} z-stack file(s)" if stacks else
                            f"{len(zs)} files named as z planes of stacks (<image>_z<n>)")
        elif gel_ev["is_gel"]:
            assay, conf = "gel", gel_ev["confidence"]
            evidence += gel_ev["evidence"] or ["DNA gel"]
            votes["gel"] = gel_ev["score"]
        elif votes.get("westernblot", 0) and votes.get("westernblot", 0) >= max(votes.get("ihc", 0), votes.get("if", 0)):
            assay, conf = "westernblot", "high" if gray >= bf else "medium"
            evidence.append(f"the sheet describes a blot ({votes['westernblot']} blot words); {len(imgs)} image(s)")
        elif fl >= max(bf, 1) or votes.get("if", 0) > votes.get("ihc", 0):
            assay = "if"
            conf = "high" if fl and votes.get("if") else "medium"
            evidence.append(f"{fl} multichannel/fluorescence image(s)" + (f"; {votes['if']} fluorescence words in the sheet" if votes.get("if") else ""))
        elif bf:
            assay = "ihc"
            conf = "high" if votes.get("ihc") else "medium"
            evidence.append(f"{bf} RGB brightfield image(s)" + (f"; {votes['ihc']} IHC words in the sheet" if votes.get("ihc") else ""))
        else:
            assay, conf = ("westernblot", "low") if gray else ("ihc", "low")
            evidence.append(f"{gray} single-channel grey image(s): a blot scan or a stained section; the sheet should say which")
    family = {"elisa": "plate", "platereader": "plate", "ihc": "image", "if": "image", "westernblot": "image",
              "ihc3d": "image", "gel": "image", "calcium": "image", "multiplex": "plate"}
    if assay and votes:
        top = max(votes, key=votes.get)
        if top != assay and votes[top] >= 2 and not votes.get(assay):
            conf = {"high": "medium", "medium": "low"}.get(conf, conf)
            evidence.append(f"but the sheet's words point to {ASSAY_LABEL.get(top, top)}")
    data_kinds = [k for k in kinds if k not in (None, "sheet")]
    other = [k for k in data_kinds if k != assay and k != family.get(assay)]
    if assay and other:
        issues.append("other data types here too: " + ", ".join(sorted(map(str, other))) + "; analyze them separately")
    if not sheet:
        issues.append("no experiment sheet: the draft below needs the conditions and what to report")
    out = {"assay": assay, "label": ASSAY_LABEL.get(assay, "unknown"), "confidence": conf, "evidence": evidence,
           "sheet": sheet.name if sheet else None, "sheet_votes": votes, "files": files, "issues": issues,
           "assays": sorted({assay if family.get(assay) == k else k for k in data_kinds})}
    out.update(_summary(assay, files))
    if assay == "multiplex":
        out.update(_multiplex_summary(folder, files))
    out["draft_sheet"] = draft_sheet(folder.name, out)
    return out


def _multiplex_summary(folder, files):
    """Samples and analytes of a multiplex folder: from the exports, or for LEGENDplex the layout file's samples."""
    mf = [f for f in files if f.get("assay") == "multiplex"]
    if any(f.get("format") == "legendplex" for f in mf):
        samples = []
        for f in files:
            if f["name"].lower().endswith((".csv", ".tsv", ".txt")) and f.get("assay") is None:
                from .tabular import rows as read_rows
                try:
                    rs = read_rows(Path(folder) / f["name"], limit=500)
                except Exception:  # noqa: BLE001
                    continue
                hdr = [c.lower() for c in (rs[0] if rs else [])]
                if "file" in hdr and "sample" in hdr:
                    samples = list(dict.fromkeys(r[hdr.index("sample")] for r in rs[1:] if len(r) > hdr.index("sample")))
        return {"samples": samples or [Path(f["name"]).stem for f in mf], "analytes": [], "format": "legendplex"}
    analytes = list(dict.fromkeys(a for f in mf for a in f.get("analytes", [])))
    samples = list(dict.fromkeys(s for f in mf for s in f.get("samples", [])))
    return {"samples": samples, "analytes": analytes, "format": mf[0].get("format") if mf else None}


def _summary(assay, files):
    s = {}
    if assay == "flow":
        fcs = [f for f in files if f["assay"] == "flow"]
        s["samples"] = [f["sample"] for f in fcs]
        panel = {}
        for f in fcs:
            for k, v in f.get("panel", {}).items():
                panel.setdefault(k, v)
        s["panel"] = panel
        mism = [f["sample"] for f in fcs if any(f.get("panel", {}).get(k) not in (None, v) for k, v in panel.items())]
        if mism:
            s["panel_differs"] = mism
    elif assay == "scrna":
        sc = next((f for f in files if f["assay"] == "scrna"), {})
        s["samples"] = sc.get("samples", [])
        s["sample_key"] = sc.get("sample_key")
        s["cells"] = sc.get("cells")
    elif assay in ("elisa", "platereader"):
        labels = sorted({lab for f in files if f.get("kind") == "map" for lab in f.get("labels", [])})
        s["samples"] = labels
    elif assay in ("ihc", "if", "westernblot", "gel"):
        s["samples"] = [Path(f["name"]).stem for f in files if f["assay"] == "image"]
    elif assay in ("bulkrna", "proteomics"):
        names = []
        for f in files:
            if f["assay"] == assay:
                names += f.get("samples") or ([f["sample"]] if f.get("sample") else [])
        s["samples"] = list(dict.fromkeys(names))
        s["formats"] = sorted({f.get("format") for f in files if f["assay"] == assay})
    elif assay == "ihc3d":
        from .assays.ihc3d import Z_PATTERN
        stems = []
        for f in files:
            if f["assay"] != "image":
                continue
            st = Path(f["name"]).stem
            st = st[:-4] if st.lower().endswith(".ome") else st
            m = re.match(Z_PATTERN, st, re.I)
            stems.append(m.group("image") if m else st)
        s["samples"] = list(dict.fromkeys(stems))
    elif assay == "survival":                                      # survival / tumour growth: animals and groups
        s.update(_survival_summary(files))
    elif assay == "calcium":          # --- calcium imaging: one movie per file, or per numbered frame series ---
        from .assays.calcium import T_PATTERN, frame_series_hint
        fr = frame_series_hint([f["name"] for f in files if f["assay"] == "image"])
        stems = []
        for f in files:
            if f["assay"] != "image":
                continue
            st = Path(f["name"]).stem
            st = st[:-4] if st.lower().endswith(".ome") else st
            m = re.match(T_PATTERN, st, re.I)
            stems.append(m.group("movie") if m and m.group("movie") in fr else st)
        s["samples"] = list(dict.fromkeys(stems))
    return s


def _survival_summary(files):
    """Animal ids and their groups from the first readable survival / measurement table."""
    import pandas as pd
    from .assays.survival import map_columns, read_table
    for f in files:
        if f.get("assay") != "survival" or not f.get("path"):
            continue
        try:
            df = read_table(f["path"])
        except Exception:  # noqa: BLE001
            continue
        m = map_columns(df)
        if "animal" not in m:
            continue
        an = pd.DataFrame({"animal": df[m["animal"]].astype(str).str.strip(),
                           "group": df[m["group"]].astype(str).str.strip() if "group" in m else "all"})
        an = an.drop_duplicates("animal")
        groups = {}
        for a, g in zip(an["animal"], an["group"]):
            groups.setdefault(g, []).append(a)
        return {"samples": list(an["animal"]), "survival_groups": groups,
                "survival_columns": {k: v for k, v in m.items()}}
    return {"samples": []}


def draft_sheet(name, d):
    """An experiment-sheet draft from what was detected; the scientist fills in conditions and what to report."""
    a = d.get("assay")
    lines = [f"# {name}", "", f"Assay: {ASSAY_LABEL.get(a, 'unknown')} (detected: {d.get('confidence')} confidence; "
             "correct it if wrong).", ""]
    samples = d.get("samples") or []
    if a == "flow":
        lines.append(f"Files: {len(samples)} FCS file(s), one per sample: {', '.join(samples[:30])}.")
        if d.get("panel"):
            lines += ["", "Panel (detector: stain, from the files):"] + [f"- {k}: {v}" for k, v in d["panel"].items()]
        lines += ["", "Conditions (one line per sample, e.g. `s1: control`):", "", "TODO",
                  "", "Report: e.g. the percentage of live cells that are T cells per sample in `summary.csv` with "
                  "columns `subject,pct_t_of_live`."]
    elif a == "scrna":
        lines += [f"Data: {d.get('cells') or '?'} cells; samples are the `{d.get('sample_key') or 'TODO'}` column: "
                  f"{', '.join(samples[:30]) or 'TODO'}.", "", "Conditions per sample:", "", "TODO", "",
                  "Report: cell types (`cell_labels.csv` with columns `cell_id,cell_type`) and their proportions per "
                  "sample (`proportions.csv`)."]
    elif a in ("elisa", "platereader"):
        lines += [f"Plate files: {', '.join(f['name'] for f in d['files'] if f['assay'] == 'plate')}.",
                  f"Plate-map labels: {', '.join(samples[:40]) or 'TODO'}.", "",
                  "Standards / controls / doses and units: TODO", "",
                  "Report: " + ("concentrations per sample in `concentrations.csv`." if a == "elisa"
                                else "IC50 per compound in `ic50.csv` (or protein / reporter values).")]
    elif a == "qpcr":
        lines += [f"Exports: {', '.join(f['name'] for f in d['files'] if f['assay'] == 'qpcr')}.", "",
                  "Reference genes: TODO (e.g. GAPDH, ACTB). Control group: TODO.", "", "Conditions per sample:", "",
                  "TODO", "", "Report: fold changes in `fold_changes.csv` with columns `sample,target,fold_change`."]
    elif a in ("ihc", "if", "westernblot"):
        lines += [f"Images: {len(samples)} file(s).", ""]
        if a == "westernblot":
            lines += ["Lanes (left to right): TODO. Target protein and loading control: TODO. Control lane(s): TODO.",
                      "", "Report: target / loading control per lane in `ratios.csv` with columns "
                      "`lane,target_over_loading`."]
        elif a == "if":
            lines += ["Channels (in order): TODO (e.g. DAPI, GFP, RFP). Pixel size (µm): TODO.", "",
                      "Report: % of cells positive per marker (and double-positive) per image or sample."]
        else:
            lines += ["Stain and marker: TODO (e.g. DAB NeuN, hematoxylin counterstain). Pixel size (µm): TODO.", "",
                      "Report: positive cells per mm² per sample."]
    elif a == "bulkrna":
        lines += [f"Count tables ({', '.join(d.get('formats') or [])}): {len(samples)} sample(s): "
                  f"{', '.join(samples[:30])}.", "", "Organism: TODO (human/mouse). Sample sheet: TODO (a CSV with "
                  "sample, condition, batch, sex columns), or one line per sample, e.g. `s1: control`.", "",
                  "Comparison: TODO (e.g. treated vs control; covariates such as batch; paired by donor?).", "",
                  "Report: differential expression (FDR 0.05) in `de_results.csv`."]
    elif a == "proteomics":
        lines += [f"Protein table ({', '.join(d.get('formats') or [])})"
                  + (f": {len(samples)} sample(s): {', '.join(samples[:30])}." if samples else "."), "",
                  "Sample sheet: TODO (sample, condition, batch). Imputation: TODO (none / down-shifted normal / kNN).",
                  "", "Comparison: TODO (e.g. treated vs control).", "",
                  "Report: differential abundance (FDR 0.05) in `proteins_de.csv`."]
    elif a == "gel":                                     # DNA gels
        lines += [f"Gel images: {len(samples)} file(s): {', '.join(samples[:30])}.", "",
                  "Ladder: TODO (product and vendor as on the tube, e.g. GeneRuler 1 kb Plus DNA Ladder, Thermo SM1331), "
                  "in lane(s) TODO.", "",
                  "Lanes (left to right): TODO (e.g. 1 = ladder; 2-9 = mice m1-m8; 10 = WT control; 11 = het control; "
                  "12 = no-template control; 13 = ladder).", "",
                  "Expected bands: TODO (e.g. WT allele 300 bp, KO allele 450 bp; het = both). For digests: the expected "
                  "fragments per lane.", "",
                  "Report: the genotype of each lane in `genotypes.csv` with columns `lane,sample,genotype`."]
    elif a == "survival":                                          # survival / tumour growth
        tabs = [f["name"] for f in d["files"] if f.get("assay") == "survival"]
        groups = d.get("survival_groups") or {}
        lines += [f"Tables: {', '.join(tabs)}.", f"Animals: {len(samples)}"
                  + (f" in {len(groups)} group(s): " + "; ".join(f"{g} ({len(v)})" for g, v in groups.items()) if groups
                     else "") + ".", "",
                  "Species, strain, sex and age: TODO (e.g. female C57BL/6 mice, 8-10 weeks). Tumour model and "
                  "implantation: TODO. Randomisation (day 0) and blinding: TODO. Sample size (how decided): TODO.", "",
                  "Event coding: TODO (e.g. status 1 = death or humane endpoint, 0 = alive at the end of the study). "
                  "Humane endpoint: TODO (e.g. tumour volume above 1500 mm³ or more than 20% weight loss). Control "
                  "group: TODO.", "",
                  "Tumour volume = L × W² / 2 from caliper length and width (mm).", "",
                  "Report: median survival per group in `medians.csv`, hazard ratios vs the control in "
                  "`hazard_ratios.csv`, and tumour growth inhibition on day TODO in `tgi.csv`."]
    elif a == "ihc3d":
        lines += [f"Z-stacks: {len(samples)} stack(s): {', '.join(samples[:30])}.", "",
                  "Channels (in order): TODO (e.g. DAPI, Ki67). Voxel size (µm, z, y, x): TODO (e.g. 1.0, 0.3, 0.3). "
                  "Nucleus diameter (µm): TODO.", "",
                  "Report: nuclei per mm³ and % marker-positive nuclei per sample (3-D counts), e.g. in `summary.csv`."]
    elif a == "multiplex":
        an = d.get("analytes") or []
        if d.get("format") == "legendplex":
            lines += [f"LEGENDplex FCS files: {len(d['files'])} (one per well). Samples: {', '.join(samples[:30]) or 'TODO'}.",
                      "", "Panel (bead ID: analyte, from the kit insert): TODO (e.g. A4 IL-5; A5 IL-13; B2 IFN-g).",
                      "Standards: TODO (e.g. C7 top 10,000 pg/mL, 4-fold to C1; C0 zero). Layout: a file,sample table."]
        else:
            lines += [f"Exports: {', '.join(f['name'] for f in d['files'] if f.get('assay') == 'multiplex')}.",
                      f"Analytes: {', '.join(an) or 'TODO'}.", f"Samples: {', '.join(samples[:30]) or 'TODO'}.", "",
                      "Standards: from the file, or TODO (top concentration, dilution factor, which label is the top)."]
        lines += ["Sample dilution: TODO (e.g. 1:2). Conditions per sample:", "", "TODO", "",
                  "Report: each sample's concentration of every analyte in `cytokines.csv` (one row per sample and "
                  "analyte, with the status: in range, <LLOQ or >ULOQ)."]
    elif a == "calcium":              # --- calcium imaging ---
        lines += [f"Movies: {len(samples)}: {', '.join(samples[:30])}.", "",
                  "Indicator: TODO (e.g. GCaMP6s, Fluo-4, Fura-2 340/380). Frame rate (Hz): TODO. Pixel size (µm): "
                  "TODO. Cell (soma) diameter (µm): TODO (e.g. 12).", "",
                  "Samples (animal, slice or culture of each movie) and conditions: TODO. Stimulus times (s), if any: "
                  "TODO.", "",
                  "Report: event rate (events/min), % active cells and event amplitude (ΔF/F) per sample, e.g. in "
                  "`summary.csv`."]
    else:
        lines.append("BenchAnalyst could not tell the assay from the files; describe it here.")
    return "\n".join(lines) + "\n"
