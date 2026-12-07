"""The start sheet (redesign 4A): after files are chosen for a new analysis, what was detected, the groups the file
names or sheets suggest, a few questions to ask of the data, and the question the scientist picks, which becomes the
agent's focus.

Everything here is deterministic (templates per assay, filled from detect.py's findings); no model is involved.

    guess_groups(detection, folder, sheet_text) -> {"field", "groups": [{name, samples}], "source"} or None
    suggestions(detection, groups, sheet_text) -> [question, ...]          3 or 4 per assay
    files_line(detection, groups) -> "8 FCS files · Flow cytometry · 2 groups found in the file names"
    focus_note(question) -> the text added to the agent's instructions
    family(assay) -> the assay as workflows name it ("if" -> "ihc")
    setup_columns(detection, folder, groups, sheet_text) -> sample columns for a workflow saved from this setup
    setup_settings(lab_settings, assay) -> the lab's settings of that assay (and the agent's), to pin in it
"""

import csv
import io
import re
from collections import Counter
from pathlib import Path

CONTROL_FIRST = re.compile(r"^(wt|wild[ -]?type|control|ctrl|vehicle|veh|untreated|naive|naïve|mock|dmso|pbs|saline|"
                           r"sham|baseline|day ?0|t0)\b", re.I)
VIABILITY = re.compile(r"^(pi|dapi|7-?aad|live/?dead|zombie|fvs|viability|sytox|l/d|ld)\b", re.I)
POPULATION = {"cd3": "T-cell", "cd19": "B-cell", "b220": "B-cell", "cd4": "CD4⁺ T-cell", "cd8": "CD8⁺ T-cell",
              "cd11b": "myeloid", "mac1": "myeloid", "nk1.1": "NK-cell", "cd56": "NK-cell", "cd14": "monocyte",
              "ly6g": "neutrophil", "cd45.1": "donor (CD45.1⁺)", "cd45.2": "CD45.2⁺", "foxp3": "Treg",
              "cd25": "CD25⁺", "f4/80": "macrophage", "ter119": "erythroid"}
ANALYTE = re.compile(r"\b(IL-?\d+[A-Za-z]?|TNF-?α|TNF-?a|TNF|IFN-?γ|IFN-?g|IFN[A-Za-z]*|CXCL\d+|CCL\d+|VEGF[A-Z]?|"
                     r"TGF-?β\d?|GM-?CSF|MCP-?1|insulin|albumin|CRP)\b")
NOUN = {"flow": "FCS file", "scrna": "count matrix", "qpcr": "qPCR export", "plate": "plate file", "image": "image"}
NOUN.update({"bulkrna": "count table", "proteomics": "protein table"})
NOUN["survival"] = "animal table"                                # survival / tumour growth
NOUN["multiplex"] = "multiplex file"                             # multiplex immunoassays


# ------------------------------------------------------------------ groups
def _ordered(groups):
    """The control-like group first (WT, vehicle, control...), the rest by name."""
    return sorted(groups, key=lambda g: (not CONTROL_FIRST.match(g["name"]), g["name"].lower()))


def _from_sample_sheet(det, folder, samples):
    for f in det.get("files") or []:
        if f.get("assay") != "sheet":
            continue
        try:
            text = (Path(folder) / f["name"]).read_text(errors="replace")
        except OSError:
            continue
        rows = list(csv.reader(io.StringIO(text), delimiter="\t" if text.count("\t") > text.count(",") else ","))
        if len(rows) < 3:
            continue
        head = [h.strip() for h in rows[0]]
        low = [h.lower() for h in head]
        isam = next((i for i, h in enumerate(low) if h in ("sample", "sample_id", "animal", "mouse", "donor", "subject",
                                                           "file", "name")), None)
        if isam is None:
            continue
        for i, h in enumerate(low):
            if i == isam or h not in ("group", "condition", "treatment", "genotype", "timepoint", "sex", "dose",
                                      "strain", "diet"):
                continue
            by = {}
            for r in rows[1:]:
                if len(r) > max(i, isam) and r[isam].strip() and r[i].strip():
                    by.setdefault(r[i].strip(), []).append(r[isam].strip())
            if 2 <= len(by) <= 8:
                return {"field": head[i], "groups": _ordered([{"name": k, "samples": v} for k, v in by.items()]),
                        "source": f"the sample sheet ({f['name']})"}
    return None


def _from_text(text, samples):
    """'w1, w2, w3 wild type; k1, k2, k3 Ifng knockout' in the experiment sheet: the words after the last sample
    named in a clause are its group."""
    if not text or not samples:
        return None
    names = sorted(samples, key=len, reverse=True)
    pat = re.compile(r"(?<![\w-])(" + "|".join(re.escape(s) for s in names) + r")(?![\w-])", re.I)
    by = {}
    for line in text.splitlines():
        for clause in re.split(r";|\.\s|\n", line):
            hits = list(pat.finditer(clause))
            if not hits:
                continue
            after = clause[hits[-1].end():]
            after = re.split(r"[(.,:\[]|\bwith\b|\bfrom\b", after, maxsplit=1)[0].strip(" -–—")
            label = re.sub(r"^(are|is|=|as|:)\s+", "", after.strip(), flags=re.I).strip()
            if not label or len(label) > 30 or len(label.split()) > 4 or re.search(r"\d", label):
                continue
            got = {m.group(1).lower() for m in hits}
            # a range 'm1 to m4' names the samples between too
            for m in re.finditer(r"([A-Za-z_]*)(\d+)\s*(?:-|–|to)\s*\1(\d+)", clause):
                for s in samples:
                    mm = re.fullmatch(re.escape(m.group(1)) + r"0*(\d+)", s, re.I)
                    if mm and int(m.group(2)) <= int(mm.group(1)) <= int(m.group(3)):
                        got.add(s.lower())
            canon = [s for s in samples if s.lower() in got]
            by.setdefault(label, [])
            by[label] += [s for s in canon if s not in by[label]]
    by = {k: v for k, v in by.items() if v}
    covered = {s for v in by.values() for s in v}
    if 2 <= len(by) <= 8 and len(covered) >= max(2, len(samples) // 2):
        return {"field": "group", "groups": _ordered([{"name": k, "samples": v} for k, v in by.items()]),
                "source": "the experiment sheet"}
    return None


CHANNEL_TOKEN = re.compile(r"(ch(annel)?|c|w|wl|wavelength)\s*\d+|dapi|hoechst|draq5|gfp|egfp|rfp|mcherry|tritc|"
                           r"fitc|cy[357]|af\d{3}", re.I)
PLATE_ROW = re.compile(r"[a-p](0?[1-9]|1[0-9]|2[0-4])?", re.I)          # a plate row or a well


def _from_names(samples):
    """Groups in the file names: a prefix before the replicate number (WT_1, KO_2; w1, k1) or one token of names
    split on _ - . and spaces, when it splits the samples into 2 to 6 groups of at least two each."""
    if len(samples) < 4:
        return None
    cands = []
    pre = {}
    for s in samples:
        m = re.match(r"^(.*?[A-Za-z])[\s_\-.]*0*\d+$", s)
        if not m:
            pre = None
            break
        pre.setdefault(m.group(1).rstrip("_-. "), []).append(s)
    if pre:
        cands.append(pre)
    toks = [re.split(r"[\s_\-.]+", s) for s in samples]
    if len({len(t) for t in toks}) == 1:
        for i in range(len(toks[0])):
            by = {}
            for s, t in zip(samples, toks):
                by.setdefault(t[i], []).append(s)
            if all(not re.fullmatch(r"\d+", k) for k in by):
                cands.append(by)
    # image names with a channel token (Channel1-13-B-01, w2_A01): channels and plate rows are not groups
    def channelish(k):                                   # 'Channel1', 'w2', or a prefix holding one ('w1_A')
        return any(CHANNEL_TOKEN.fullmatch(t) for t in re.split(r"[\s_\-.]+", k))
    imaging = any(all(channelish(k) for k in by) for by in cands)
    for by in cands:
        if all(channelish(k) for k in by) or (imaging and all(PLATE_ROW.fullmatch(k) for k in by)):
            continue
        if 2 <= len(by) <= 6 and all(len(v) >= 2 for v in by.values()):
            return {"field": "group", "groups": _ordered([{"name": k, "samples": v} for k, v in by.items()]),
                    "source": "the file names"}
    return None


def guess_groups(det, folder, sheet_text=""):
    samples = [str(s) for s in (det.get("samples") or [])]
    return (_from_survival_table(det) or _from_sample_sheet(det, folder, samples) or _from_text(sheet_text, samples)
            or _from_names(samples))


def _from_survival_table(det):
    """Survival / tumour growth: the groups are the data table's own group column."""
    g = det.get("survival_groups") if det.get("assay") == "survival" else None
    if not g or not 2 <= len(g) <= 8:
        return None
    return {"field": "group", "groups": _ordered([{"name": k, "samples": v} for k, v in g.items()]),
            "source": "the animal table"}


# ------------------------------------------------------------------ questions
def _markers(det):
    out = []
    for v in (det.get("panel") or {}).values():
        m = str(v).split()[0] if str(v).strip() else ""
        if m and not VIABILITY.match(m) and m not in out:
            out.append(m)
    return out


def _pop(marker):
    """A population name for a marker; 'Ly65/Mac1' (one stain, two names) is looked up by each name."""
    for part in [marker] + re.split(r"[/,]", marker):
        if part.strip().lower() in POPULATION:
            return POPULATION[part.strip().lower()]
    return f"{marker}⁺"


def _is_mass_noun(pop):
    """'donor (CD45.1⁺)' and 'CD25⁺' read as 'is ...'; 'T-cell' takes a plural ('are T-cells')."""
    return pop.endswith(("⁺", ")")) or pop in ("myeloid", "erythroid")


_W = r"(?<![a-z0-9])"                     # a token edge in file names too ('bca_lys_plate.csv'), where \b sees '_'
_E = r"(?![a-z0-9])"
PROTEIN_PLATE = re.compile(_W + r"(bca|micro ?bca|bsa|bradford|lowry)" + _E + r"|protein assay", re.I)
REPORTER_PLATE = re.compile(_W + r"(luc|luciferase|rlu|nanoluc)" + _E + r"|firefly|renilla|readthrough|reporter", re.I)
KINETIC_PLATE = re.compile(_W + r"(od600|vmax)" + _E + r"|kinetic|growth curve|doubling time", re.I)
GENOTYPING = re.compile(r"genotyp|allele|\bwt\b|wild[ -]?type|\bko\b|\bhet\b|knock[ -]?out|knock[ -]?in|flox|\bcre\b|"
                        r"transgen", re.I)


def _plate_kind(det, sheet_text):
    """What a plate-reader experiment measures, from the file names, plate-map labels and sheet: 'protein'
    (BCA / Bradford standard curve), 'reporter' (dual luciferase), 'kinetic' (growth / enzyme time course) or 'dose'."""
    text = " ".join([f.get("name", "") for f in det.get("files") or []] + [str(s) for s in det.get("samples") or []]
                    + [sheet_text or ""])
    for kind, pat in (("protein", PROTEIN_PLATE), ("reporter", REPORTER_PLATE), ("kinetic", KINETIC_PLATE)):
        if pat.search(text):
            return kind
    return "dose"


def suggestions(det, groups=None, sheet_text=""):
    """3 or 4 questions for this assay and these groups, the most specific first and 'everything' last."""
    a = det.get("assay")
    g = [x["name"] for x in (groups or {}).get("groups", [])]
    two = len(g) == 2
    vs = f"between {g[0]} and {g[1]}" if two else (f"between the groups ({', '.join(g[:4])})" if g else "")
    out = []
    if a == "flow":
        mk = _markers(det)
        p1 = _pop(mk[0]) if mk else "T-cell"
        if g:
            out.append(f"Do {p1} percentages differ {vs}?")
        else:
            out.append(f"What share of live cells is {p1} in each sample?" if _is_mass_noun(p1)
                       else f"What share of live cells are {p1}s in each sample?")
        if len(mk) > 1:
            out.append(f"Does the {_pop(mk[1])} share change {vs}?" if g else
                       f"How do {_pop(mk[1])} percentages compare across samples?")
        out.append("Are any files unusable (duplicates, too few events, empty channels)?")
        out.append("Just gate and report every population")
    elif a == "elisa":
        m = ANALYTE.search(sheet_text or "")
        an = m.group(1) if m else None
        if g:
            out.append(f"Does {an} differ {vs}?" if an else f"Do the concentrations differ {vs}?")
        out.append(f"Which samples are within the quantifiable range, and what is their {an} concentration?" if an
                   else "Which samples are within the quantifiable range, and what are their concentrations?")
        out.append("Is the standard curve good enough to trust (fit, range, replicate CVs)?")
        out.append("Just report every sample's concentration")
    elif a == "qpcr":
        if two:
            out.append(f"Which genes change in {g[1]} compared with {g[0]}?")
        elif g:
            out.append(f"Which genes change {vs}?")
        out.append("Are the reference genes stable across samples?")
        out.append("Are any wells unreliable (late Ct, signal in the no-template controls, replicate spread)?")
        out.append("Just report fold changes for every gene")
    elif a == "platereader":
        kind = _plate_kind(det, sheet_text)
        if kind == "protein":
            out.append("What is each sample's protein concentration, read off the standard curve?")
            out.append("Are the samples inside the standards' range, and is the curve straight enough to use?")
            out.append("Are any replicate wells or blanks off (CVs, outliers)?")
            out.append("Just report every sample's concentration")
        elif kind == "reporter":
            out.append("What is each construct's normalized reporter activity (firefly / renilla)?")
            out.append("How does each construct compare with its own control?")
            out.append("Are any wells or plates unreliable (low renilla, replicate spread, plate-to-plate drift)?")
            out.append("Just report every ratio")
        elif kind == "kinetic":
            out.append("What is each well's rate: growth rate and doubling time, or Vmax?")
            out.append(f"Do the rates differ {vs}?" if g else "Which wells lag, plateau early or never grow?")
            out.append("Are the curves usable (blank drift, saturation, condensation, edge wells)?")
            out.append("Just report every curve's rate")
        else:
            out.append("What is each compound's IC50?")
            out.append("Which compounds reach a full dose-response, and which do not?")
            out.append("Is the plate good enough to trust (Z′, edge effects)?")
            out.append("Just report every readout")
    elif a == "westernblot":
        stems = [s for s in (det.get("samples") or []) if not re.search(r"gapdh|actin|tubulin|_tp\b|total|ponceau|"
                                                                        r"revert|stain", str(s), re.I)]
        tgt = re.split(r"[_\-\s]", stems[0])[-1] if stems else "the target"
        if g:
            out.append(f"Does {tgt} (relative to the loading control) differ {vs}?")
        out.append(f"How does {tgt} change across the lanes, normalized to the loading control?")
        out.append("Are any bands saturated or lanes uneven?")
        out.append("Just quantify every lane")
    elif a == "gel" and (not (sheet_text or "").strip() or GENOTYPING.search(sheet_text)):  # DNA gels: genotyping PCR
        out.append("Which genotype is each sample (from the expected band sizes)?")
        out.append("Are the controls clean (nothing in the no-template control, positive controls right)?")
        out.append("What size is each band, and does any lane show an unexpected band?")
        out.append("Just size every band and call every lane")
    elif a == "gel":                                  # DNA gels: a sheet that names no genotypes (sizing)
        out.append("What size is each band, read against the ladder?")
        out.append("Does any lane show an unexpected, missing or smeared band?")
        out.append("Is the gel good enough to size from (ladder fit, smiling, saturated bands)?")
        out.append("Just size every band")
    elif a in ("if", "ihc", "ihc3d"):
        if g:
            out.append(f"Does the share of positive cells differ {vs}?")
        out.append("What percentage of cells is positive for each marker in each sample?")
        out.append("Are any images out of focus, saturated or unevenly lit?")
        out.append("Just segment the cells and report everything")
    elif a == "bulkrna":
        if two:
            out.append(f"Which genes are differentially expressed in {g[1]} compared with {g[0]}?")
        elif g:
            out.append(f"Which genes differ {vs}?")
        out.append("Do the samples group by condition, and is any sample an outlier or a swap?")
        out.append("Which pathways or gene sets change?")
        out.append("Just run QC and differential expression for every comparison")
    elif a == "proteomics":
        if two:
            out.append(f"Which proteins change in abundance in {g[1]} compared with {g[0]}?")
        elif g:
            out.append(f"Which proteins differ {vs}?")
        out.append("How much is missing, and do the hits depend on imputed values?")
        out.append("Are any samples contaminated or short of identifications?")
        out.append("Just filter, normalize and test every comparison")
    elif a == "multiplex":                         # multiplex immunoassays (Luminex, Bio-Plex, MSD, LEGENDplex)
        an = det.get("analytes") or []
        some = ", ".join(an[:3]) + (" ..." if len(an) > 3 else "") if an else "the cytokines"
        if g:
            out.append(f"Which analytes ({some}) differ {vs}?")
        out.append("Which analytes can be quantified, and which samples are below or above the range?")
        out.append("Are the standard curves and bead counts good enough to trust (hook effect, low beads, blanks)?")
        out.append("Just report every sample's concentrations")
    elif a == "survival":                                          # survival / tumour growth
        treated = [x for x in g if not CONTROL_FIRST.match(x)]
        ctrl = next((x for x in g if CONTROL_FIRST.match(x)), g[0] if g else "control")
        if g:
            out.append(f"Does {treated[0] if treated else 'treatment'} prolong survival compared with {ctrl}?")
            out.append(f"How much does {treated[0] if treated else 'treatment'} slow tumour growth (TGI) compared "
                       f"with {ctrl}?")
        else:
            out.append("What is the median survival, and how do the survival curves compare?")
        out.append("Are the data sound (event coding, humane-endpoint dropouts, starting volumes, weight loss)?")
        out.append("Just analyze survival and tumour growth")
    elif a == "calcium":              # --- calcium imaging ---
        if g:
            out.append(f"Does the calcium event rate differ {vs}?")
        out.append("How active are the cells: event rate, % active cells and event amplitude per sample?")
        out.append("Are the movies usable (motion, photobleaching, focus drift, saturated cells)?")
        out.append("Just find the cells and report everything")
    elif a == "scrna":
        out.append("Which cell types are present, and in what proportions per sample?")
        if g:
            out.append(f"Do cell-type proportions differ {vs}?")
        out.append("Which clusters look like doublets or low-quality cells?")
        out.append("Just cluster, annotate and report everything")
    else:
        out = ["What does this data show?", "Are there any problems with the files?", "Just analyze everything"]
    if len(out) > 4:                       # keep the specific ones and 'everything'
        out = out[:3] + out[-1:]
    return out


def files_line(det, groups=None):
    kinds = Counter(f.get("assay") for f in det.get("files") or [] if f.get("assay") not in (None, "sheet"))
    parts = []
    for k, n in kinds.most_common(2):
        noun = NOUN.get(k, "file")
        parts.append(f"{n} {noun if n == 1 else (noun + 'es' if noun.endswith('x') else noun + 's')}")
    if not parts:
        parts.append(f"{len(det.get('files') or [])} files")
    if det.get("assay"):
        parts.append(det.get("label") or det["assay"])
    if groups and groups.get("groups"):
        n = len(groups["groups"])
        parts.append(f"{n} group{'s' if n != 1 else ''} found in {groups['source']}")
    return " · ".join(parts)


# ------------------------------------------------------------------ the agent's focus
FOCUS_NOTE = """

The scientist's question for this analysis: "{q}"
Answer it first: plan the steps so the result that answers it is computed early, and start the report with a
one-sentence headline that answers this question directly, citing its numbers as [[artifact_id]]. If the data cannot
answer it (too few samples, a missing group or stain), say so in that first sentence and why. Then cover the rest the
sheet asks for.
"""


def clean_question(q):
    q = re.sub(r"\s+", " ", str(q or "")).strip().strip('"“”')
    return q[:300]


def focus_note(question):
    q = clean_question(question)
    return FOCUS_NOTE.format(q=q.replace('"', "'")) if q else ""


# ------------------------------------------------------------------ saving this setup as a workflow
FAMILY = {"if": "ihc"}                     # what the detector calls an assay -> what the recipe (and workflows) call it
SETTINGS_ASSAY = {"ihc3d": "ihc"}           # the settings of these assays live under another name
SAMPLE_ID = ("sample", "sample_id", "animal", "mouse", "donor", "subject", "file", "name", "well", "id")
COLUMNS_LINE = re.compile(r"^Sample columns[^:\n]*:\s*(.+?)\.?\s*$", re.M | re.I)


def family(assay):
    return FAMILY.get(assay, assay) if assay else None


def setup_columns(det, folder, groups=None, sheet_text=""):
    """The sample columns of a workflow saved from this setup: a sample sheet's columns (all but the sample id), else
    the field the groups were found in, else the sheet's own "Sample columns: ..." line."""
    for f in det.get("files") or []:
        if f.get("assay") != "sheet":
            continue
        try:
            text = (Path(folder) / f["name"]).read_text(errors="replace")
        except OSError:
            continue
        head = next(csv.reader(io.StringIO(text), delimiter="\t" if text.count("\t") > text.count(",") else ","), [])
        cols = [h.strip() for h in head if h.strip() and h.strip().lower() not in SAMPLE_ID]
        if cols and len(cols) < len(head):
            return cols[:12]
    if groups and groups.get("field"):
        return [groups["field"]]
    m = COLUMNS_LINE.search(sheet_text or "")
    if m:
        return [c.strip() for c in m.group(1).split(",") if c.strip()][:12]
    return []


def setup_settings(lab, assay):
    """The lab's pinned settings for this assay and the agent's, to pin in a workflow saved from this setup."""
    from .settings import BY_KEY
    a = SETTINGS_ASSAY.get(assay, assay)
    return {k: v for k, v in (lab or {}).items() if k in BY_KEY and BY_KEY[k].assay in (a, "agent")}
