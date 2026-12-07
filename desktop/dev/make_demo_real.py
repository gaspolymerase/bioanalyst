"""Rebuild ~/Code/cs2680-scratch/demo-real/: one folder of real, public data per BenchAnalyst assay, to try the app.

    nice -n 19 .venv/bin/python desktop/dev/make_demo_real.py [--out DIR] [--only 04-qpcr-yuan2006 ...] [--verify-only]

Each folder holds the data as the instrument or pipeline delivered them (converted only where BenchAnalyst cannot read
the delivered format, and said so in SOURCE.md), an `experiment.md` in the start-sheet style, and a `SOURCE.md`
(source, licence, citation, what was trimmed). Expected values and truth never sit in the folder the app reads: they
are in `demo-real-answers/<folder>/`, a sibling of the demo folder, (EXPECTED.md plus truth tables; no image, FCS, h5ad or sheet-named files there, so the
app never sees them). README.md is filled from desktop/dev/demo_real_README.md.

Sources are the local downloads under ~/Code/cs2680-scratch (public-validation, public-*, benchanalyst-data); see
eval/PUBLIC-VALIDATION.md and eval/PUBLIC-AGENT.md. Two small packages were downloaded for this demo and are kept
there too: ELISAtools 0.1.8 (CRAN, MIT; public-elisa/) and seahtrue 1.8.0 (Bioconductor, Artistic-2.0;
public-seahorse/). A missing source is downloaded again only for those two; anything else missing is reported.

After building, every folder is checked without a model: detect.detect_folder (the assay and the draft sheet),
start_sheet (groups, suggested questions, the files line) and the Raw data previews (web_preview), as the shell
would call them. The results are printed, written to `demo-real-answers/verification.json`, and summarised in README.md.
"""

import argparse
import csv
import io
import json
import re
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SCR = Path.home() / "Code/cs2680-scratch"
OUT = SCR / "demo-real"
PV = SCR / "public-validation"
BD = SCR / "benchanalyst-data"
RES = ROOT / "eval/public_validation/results"
TEMPLATE = Path(__file__).with_name("demo_real_README.md")


def answers_root(out):
    """Expected results, truth tables and the README (which quotes them) live beside the demo folder, never in it:
    a run on the demo folder itself could read anything inside it."""
    return out.parent / f"{out.name}-answers"
ELISATOOLS = ("https://cran.r-project.org/src/contrib/ELISAtools_0.1.8.tar.gz", SCR / "public-elisa/elisatools")
SEAHTRUE = ("https://bioconductor.org/packages/release/bioc/src/contrib/seahtrue_1.8.0.tar.gz",
            SCR / "public-seahorse/seahtrue")
FOLDERS = {}


def folder(name, assay, minutes, source, licence, tests, expected, note=None):
    """Register a builder: the folder name, the assay detect.py should find, how long an analysis should take, the
    README's one-line source, licence, what it tests and the expected result."""
    def deco(fn):
        FOLDERS[name] = {"build": fn, "assay": assay, "minutes": minutes, "source": source, "licence": licence,
                         "tests": tests, "expected": expected, "note": note}
        return fn
    return deco


# ------------------------------------------------------------------ helpers
def put(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n")


def cp(src, dst):
    src, dst = Path(src), Path(dst)
    if not src.exists():
        raise FileNotFoundError(f"source missing: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def source_md(d, name, body):
    put(d / "SOURCE.md", f"""# Source of this folder

{body.strip()}

Expected results are kept outside the data folders, where the app cannot read them; this file holds none.
Rebuilt by `project/desktop/dev/make_demo_real.py`.
""")


def rows_where(path, pred):
    with open(path, newline="") as f:
        r = csv.DictReader(f)
        return r.fieldnames, [row for row in r if pred(row)]


def write_rows(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def fetch_package(url_dir, members):
    """The extracted package folder, downloading the tarball (into its own folder) when it is not there yet."""
    url, d = url_dir
    tgz = d / url.rsplit("/", 1)[1]
    if not tgz.exists():
        d.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as r:
            tgz.write_bytes(r.read())
    with tarfile.open(tgz) as t:
        for m in members:
            if not (d / m).exists():
                t.extract(m, d, filter="data")
    return d


# ------------------------------------------------------------------ 1. flow cytometry
@folder("01-flow-hsct", "flow", "5-10", "FlowCAP-I HSCT (CRAN `ks` 1.15.3 `hsct` data), 4 mice, FCS", "GPL-2/3 (ks package)",
        "gating without FSC/SSC, live/dead on PI, donor vs host (CD45.1/CD45.2), myeloid share",
        "% donor of live, % Mac1+ of donor and of host per mouse, from the manual gates (in demo-real-answers)")
def build_flow(d, ans):
    src = BD / "task_hsct"
    for s in ("05", "06", "09", "12"):
        cp(src / f"subject_{s}.fcs", d / f"subject_{s}.fcs")
    put(d / "experiment.md", """
# Donor chimerism after bone marrow transplant (FlowCAP-I HSCT)

Bone marrow from four recipient mice after a haematopoietic stem cell transplant, one FCS file each: subject_05,
subject_06, subject_09, subject_12. No FSC/SSC were recorded, so there is no scatter gate.

Panel: FL1-H CD45.1 FITC (donor-derived leukocytes), FL2-H Ly65/Mac1 PE (myeloid cells), FL3-H PI (dead cells),
FL4-H CD45.2 APC (host leukocytes).

Conditions: all four mice are transplant recipients from the same experiment; there is no control group, so report the
mice side by side.

Question: what share of live cells is donor-derived in each mouse, and how many of the donor and of the host cells are
myeloid (Ly65/Mac1+)?

Report per mouse in `summary.csv` with columns `subject,pct_donor_of_live,pct_mac1_of_donor,pct_mac1_of_host`, and say
how the gates were placed.
""")
    source_md(d, d.name, """
**Data.** FlowCAP-I "HSCT" set (Aghaeepour N et al., Nat Methods 2013;10:228-238): mouse bone marrow after a
haematopoietic stem cell transplant, 4 subjects, 4 fluorescence channels, as bundled in the CRAN package `ks`
1.15.3 (`data(hsct)`; https://cran.r-project.org/src/contrib/ks_1.15.3.tar.gz).

**Licence.** `ks` is GPL-2 | GPL-3; the data are the FlowCAP-I challenge data redistributed in it.

**What was done.** `ks` ships the events as an R matrix, not FCS. The four FCS files are the copies written once by
`baselines/make_hsct_task.py` (values unchanged, one FCS per subject, panel in $PnS), taken from
`~/Code/cs2680-scratch/benchanalyst-data/task_hsct/` (sha256 in that folder's SOURCES-nonscrna.md). Nothing trimmed.
""")
    import pandas as pd
    lab = pd.read_csv(BD / "labels/hsct_labels.csv")
    cp(BD / "labels/hsct_labels.csv", ans / "hsct_event_labels.csv")
    n = lab.groupby(["subject", "truth_population"]).size().unstack(fill_value=0)
    rows = []
    for s, r in n.iterrows():
        donor = r.get("donor_mac1neg", 0) + r.get("donor_mac1pos", 0)
        host = r.get("host_mac1neg", 0) + r.get("host_mac1pos", 0)
        rows.append({"subject": s, "events": int(r.sum()), "dead": int(r.get("dead", 0)),
                     "pct_donor_of_live": round(100 * donor / (donor + host), 2),
                     "pct_mac1_of_donor": round(100 * r.get("donor_mac1pos", 0) / donor, 2) if donor else "",
                     "pct_mac1_of_host": round(100 * r.get("host_mac1pos", 0) / host, 2) if host else ""})
    write_rows(ans / "summary_from_manual_gates.csv", list(rows[0]), rows)
    tab = "\n".join(f"| {r['subject']} | {r['pct_donor_of_live']} | {r['pct_mac1_of_donor']} | {r['pct_mac1_of_host']} |"
                    for r in rows)
    expected = "% donor of live (manual gates): " + ", ".join(
        f"{r['subject'].replace('subject_', '')} {r['pct_donor_of_live']:.1f}%" for r in rows)
    put(ans / "EXPECTED.md", f"""
# 01-flow-hsct: expected result

Truth: the FlowCAP-I manual gates that come with the data (one population per event: dead, donor Mac1-/+, host
Mac1-/+), in `hsct_event_labels.csv` (`event_index` = 0-based row in the FCS file). From those labels
(`summary_from_manual_gates.csv`; live = all events that are not dead):

| subject | % donor of live | % Mac1+ of donor | % Mac1+ of host |
|---|---|---|---|
{tab}

So subjects 05 and 06 are mostly donor (engrafted, few myeloid cells), 09 and 12 mostly host with many Mac1+ host
cells. The benchmark (`eval/`, ca5090 suite) scores per-event agreement with these labels.
""")
    return {"expected": expected}


# ------------------------------------------------------------------ 2. ELISA
def _softmax_sections(text):
    lines = text.splitlines()
    plate = next(i for i, l in enumerate(lines) if l.startswith("Plate:"))
    hdr = lines[plate + 1].split("\t")
    wells = [h for h in hdr if re.fullmatch(r"[A-H]\d{1,2}", h)]
    data = [l.split("\t") for l in lines[plate + 2:plate + 6] if l.strip()]
    r450 = [float(x) for x in data[0][2:2 + len(wells)]]
    r620 = [float(x) for x in data[1][2:2 + len(wells)]]
    groups, cur = {}, None
    for l in lines:
        if l.startswith("Group:"):
            cur = l.split(":", 1)[1].strip()
            groups[cur] = []
        elif cur and l.startswith("~End"):
            cur = None
        elif cur is not None and l.startswith("Group Column"):
            cur = None                       # the formula table below the data: not wells
        elif cur is not None and l.strip():
            groups[cur].append(l.split("\t"))
    return wells, r450, r620, groups


@folder("02-elisa-softmax", "elisa", "3-6", "ELISAtools 0.1.8 example plate (SoftMax Pro export, 450/620 nm)", "MIT",
        "4PL fit, quantifiable range, samples near the bottom of the curve, dilution",
        "SoftMax Pro (with masked wells): P1-P15 13.6-79.7 pg/mL in the well (x10 = 136-797); most samples sit near or "
        "below the 46.9 pg/mL standard, so expect several <LLOQ")
def build_elisa(d, ans):
    pkg = fetch_package(ELISATOOLS, ["ELISAtools/inst/extdata/Assay_2.txt", "ELISAtools/LICENSE",
                                     "ELISAtools/DESCRIPTION"])
    raw = (pkg / "ELISAtools/inst/extdata/Assay_2.txt").read_bytes().decode("latin-1")
    wells, r450, r620, groups = _softmax_sections(raw)
    reduced = {w: round(a - b, 4) for w, a, b in zip(wells, r450, r620)}
    # the plate map: SoftMax Pro's own template, from the well lists of its Group sections
    label = {}
    std_name = {}
    for row in groups["Standards"][1:]:
        if len(row) > 3 and re.fullmatch(r"[A-H]\d{1,2}", row[3].strip()):
            if row[0].strip():
                cur = f"s{row[0].strip()}"
                std_name[cur] = row[1].strip()
            label[row[3].strip()] = cur
    for g, key in (("Unk_Dilution", 1), ("Control", 1)):
        for row in groups[g][1:]:
            if len(row) > key and re.fullmatch(r"[A-H]\d{1,2}", row[key].strip()):
                if row[0].strip():
                    cur = row[0].strip() if g != "Control" else "Control"
                label[row[key].strip()] = cur
    rows_ = "ABCDEFGH"

    def grid(values, title):
        out = io.StringIO()
        w = csv.writer(out)
        for t in title:
            w.writerow([t])
        w.writerow([""] + list(range(1, 13)))
        for r in rows_:
            w.writerow([r] + [values.get(f"{r}{c}", "") for c in range(1, 13)])
        return out.getvalue()

    (d / "plate1_OD450-620.csv").parent.mkdir(parents=True, exist_ok=True)
    (d / "plate1_OD450-620.csv").write_text(grid(reduced, ["Plate1 (SoftMax Pro), endpoint absorbance",
                                                          "OD450 - OD620 (reference wavelength subtracted)"]))
    (d / "plate1_layout.csv").write_text(grid(label, []))
    put(d / "standards.csv", "label,conc\n" + "\n".join(f"{k},{float(v):g}" for k, v in std_name.items()))
    put(d / "experiment.md", """
# Sandwich ELISA, plate 1 (SoftMax Pro run of 18 Sept 2009)

One 96-well sandwich ELISA plate read on a Molecular Devices plate reader at 450 nm with a 620 nm reference.
`plate1_OD450-620.csv` holds each well's OD450 minus OD620, as SoftMax Pro reports it; `plate1_layout.csv` is the
plate map; `standards.csv` gives the standard concentrations in pg/mL.

Standards s1-s8 in triplicate (columns 1-3): 3000 pg/mL, then 2-fold dilutions down to 46.9 pg/mL (s7); s8 is the
zero standard (0 pg/mL). Samples P1-P15 in triplicate, each diluted 1:10 before loading; one assay control
("Control") in triplicate. The source does not name the analyte.

Question: which samples are inside the quantifiable range of the standards, and what are their concentrations?

Report each sample's concentration (corrected for the 1:10 dilution) in `concentrations.csv`, with samples outside the
range reported as such, and say whether the standard curve can be trusted.
""")
    source_md(d, d.name, f"""
**Data.** The example plate `inst/extdata/Assay_2.txt` of the CRAN package ELISAtools 0.1.8 (Feng F, "ELISAtools: ELISA
Data Analysis with Batch Correction", doi:10.1101/483800; https://cran.r-project.org/package=ELISAtools). It is a
Molecular Devices SoftMax Pro text export ("##BLOCKS", plate block "Endpoint Absorbance Raw", wavelengths 450 620), run
dated 9/18/2009 in the package's design file.

**Licence.** MIT (the package's LICENSE: YEAR 2019, COPYRIGHT HOLDER Feng Feng).

**What was done.** BenchAnalyst reads plate grids and long tables, not SoftMax Pro's block format, so the plate block
was written out as a 96-well grid: `plate1_OD450-620.csv` = the 450 nm read minus the 620 nm read per well (4 decimals;
equal to SoftMax's own "Value" column to its 3 decimals). The plate map is SoftMax Pro's template, taken from the well
lists of the export's Standards, Unk_Dilution and Control groups (the package's separate annotation file
`AnExp_2plate.txt` shows a generic layout that does not match this plate: its control wells read like samples).
The SoftMax export itself also holds SoftMax's back-calculated concentrations and the wells its user masked; it is
kept with the answers, not here. Nothing else changed; no well removed.
""")
    cp(pkg / "ELISAtools/inst/extdata/Assay_2.txt", ans / "Assay_2_softmax_export.txt")
    res = []
    for row in groups["Unk_Dilution"][1:]:
        if len(row) > 9 and row[0].strip():
            res.append({"sample": row[0].strip(), "mean_result_pg_ml_in_well": row[5].strip(),
                        "cv_pct": row[7].strip(), "dilution": row[8].strip(), "adj_result_pg_ml": row[9].strip()})
    masked = [row[3].strip() for row in groups["Standards"][1:] if len(row) > 4 and row[4].strip() == "Masked"]
    masked += [row[1].strip() for row in groups["Unk_Dilution"][1:] if len(row) > 2 and row[2].strip() == "Masked"]
    # BenchAnalyst's ELISA module on these files (no model), every sample at 1:10 as the sheet says
    import tempfile
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import elisa as em
    lay = em.read_grid_or_long(d / "plate1_layout.csv", "label")
    with tempfile.TemporaryDirectory() as tmp:
        plate = em.ElisaPlate(ArtifactStore(tmp), "plate1", em.read_grid_or_long(d / "plate1_OD450-620.csv"), lay,
                              em.read_standards(d / "standards.csv"), {lab: 10.0 for lab in set(lay.values())}, "pg/mL")
        out = plate.analyze()
    mod = {s["sample"]: s for s in out["samples"]}
    for r in res:
        m = mod.get(r["sample"], {})
        r["benchanalyst_module_status"] = m.get("status")
        r["benchanalyst_module_pg_ml"] = round(m["conc"], 1) if m.get("conc") is not None else ""
    write_rows(ans / "softmax_results.csv", list(res[0]), res)
    fit = f"R² {plate.fit_params['r2']:.4f}, range {out.get('lloq')}-{out.get('uloq')} pg/mL in the well"
    finds = ", ".join(sorted({f.code for f in plate.findings}))
    tab = "\n".join(f"| {r['sample']} | {r['mean_result_pg_ml_in_well']} | {r['adj_result_pg_ml']} | "
                    f"{r['benchanalyst_module_status']} {r['benchanalyst_module_pg_ml']} |" for r in res)
    put(ans / "EXPECTED.md", f"""
# 02-elisa-softmax: expected result

No published concentrations exist for this plate. The reference is SoftMax Pro's own analysis, stored in the export
(`Assay_2_softmax_export.txt`, groups Standards / Unk_Dilution / Control; parsed into `softmax_results.csv`). SoftMax
interpolated on its standard curve after its user masked wells {", ".join(masked)}; BenchAnalyst gets every well.

| sample | SoftMax mean result in the well (pg/mL) | SoftMax x10 dilution (pg/mL) | BenchAnalyst module, x10 (pg/mL) |
|---|---|---|---|
{tab}

BenchAnalyst's ELISA module on these files, run while building (no model; 4PL; every label at 1:10): {fit};
findings {finds}. An analysis with the model should land on these numbers if it uses the same settings.

Control: SoftMax 846.8 pg/mL (in the well; wells F11, G10, G11).

What to expect from BenchAnalyst: the samples read OD 0.037-0.114 (450-620), around the two lowest standards (s7 46.9
pg/mL at OD ~0.06; s6 93.75 at ~0.13) and the zero standard (~0.03). SoftMax reports a number for every sample because
it interpolates down to its smallest standard value (the zero standard); BenchAnalyst reports only inside the range
its standards recover (80-120%) with acceptable precision, so the lowest samples come back `<LLOQ` (table above). The
in-range samples come out higher than SoftMax's: SoftMax fitted with its masked wells left out (and its own curve
model), BenchAnalyst with every well; the replicates SoftMax masked raise the replicate-CV finding here.
""")
    inr = [r["benchanalyst_module_pg_ml"] for r in res if r["benchanalyst_module_status"] == "ok"]
    low = [r["sample"] for r in res if r["benchanalyst_module_status"] == "<LLOQ"]
    return {"expected": f"module (no model): {', '.join(low)} <LLOQ; the rest {min(inr):g}-{max(inr):g} pg/mL "
                        f"after x10 (SoftMax, with its masked wells: 136-797 for all 15)"}


# ------------------------------------------------------------------ 3. plate reader
@folder("03-platereader-gdsc2", "platereader", "8-15", "GDSC2 release 8.5, raw CellTiter-Glo plate (DEL cell line, scan 2956)",
        "GDSC terms (free for academic, non-commercial research)",
        "1536-well plate, ~100 drugs x 7 doses, absolute IC50, curves that never reach 50%",
        "most drugs '> max dose'; in-range IC50s close to GDSC2's published LN_IC50 (see demo-real-answers)")
def build_gdsc(d, ans):
    src = PV / "agent_tasks/plate_gdsc2_del"
    cp(src / "gdsc_2956_reads.csv", d / "gdsc_2956_reads.csv")
    cp(src / "gdsc_2956_map.csv", d / "gdsc_2956_map.csv")
    put(d / "experiment.md", """
# Drug screen, DEL cells (GDSC2 CellTiter-Glo plate 2956)

One 1536-well plate of one cancer cell line (DEL), read for CellTiter-Glo luminescence 72 h after drug addition.
`gdsc_2956_reads.csv`: one luminescence value per well. `gdsc_2956_map.csv`: each well's role: blank (medium only),
vehicle (DMSO), compound (drug `D<id>` at a concentration in µM; 7 doses per drug, one well per dose, half-log or
4-fold dilutions), sample (untreated, positive-control and seeding-control wells, not used for normalization). Wells
not in the map were not used.

Normalize each drug to the blank (0%) and DMSO (100%) wells and fit a dose-response curve.

Question: what is each drug's IC50 on DEL cells (the absolute IC50: the dose giving 50% viability, not the curve
midpoint), and which drugs never reach it within the tested doses?

Report `ic50.csv` with columns `compound,ic50,status,ic50_text` (one row per drug; IC50 in µM; status ok, > max dose,
< min dose, between doses or not determined), and the plate's quality.
""")
    source_md(d, d.name, """
**Data.** Genomics of Drug Sensitivity in Cancer (GDSC), release 8.5, Wellcome Sanger Institute
(https://cog.sanger.ac.uk/cancerrxgene/GDSC_release8.5/; Iorio F et al., Cell 2016;166:740-754; Yang W et al.,
Nucleic Acids Res 2013). `GDSC2_public_raw_data_27Oct23.csv.zip`: raw CellTiter-Glo intensities per well.

**Licence.** GDSC terms of use: free for academic and non-commercial research.

**What was done.** One plate (SCAN_ID 2956, cell line DEL, drug set 159), the fourth plate in the file. GDSC
distributes one long table for all plates, so this plate's rows were written as a well/intensity table and a plate map
from GDSC's own tags (B = blank, NC-1 = DMSO vehicle, L*/R*-D*-S = compound at CONC, other controls = sample), values
unchanged (`eval/public_validation/platereader_gdsc.py`, copied from
`~/Code/cs2680-scratch/public-validation/agent_tasks/plate_gdsc2_del/`).
""")
    f, rows = rows_where(RES / "platereader_gdsc_ic50.csv", lambda r: r["scan"] == "2956")
    write_rows(ans / "gdsc2_published_vs_module_2956.csv", f, rows)
    ok = [r for r in rows if r["status_abs"] == "ok"]
    put(ans / "EXPECTED.md", f"""
# 03-platereader-gdsc2: expected result

Reference: GDSC2's published fits (`GDSC2_fitted_dose_response_27Oct23.xlsx`, LN_IC50 as an absolute IC50 from a
mixed-effects model across cell lines, which may extrapolate past the highest dose). Per drug, with BenchAnalyst's
module-only result (no model) from `eval/public_validation/platereader_gdsc.py`: `gdsc2_published_vs_module_2956.csv`
({len(rows)} drugs; columns `ic50_abs`/`status_abs` = the module's absolute IC50, `ic50_published` in µM,
`published_call`).

- {len(ok)} drugs have an in-range absolute IC50 in the module run; most drugs are `> max dose`, as GDSC calls them.
- Over the four plates (PUBLIC-VALIDATION.md section 2): absolute IC50 r = 0.975 on log10 against GDSC, median
  1.22-fold apart, 92% of range calls consistent. The agent on this plate set (PUBLIC-AGENT.md): r = 0.9992 against the
  module, median 1.05-fold from published.
- Expected findings: incomplete curves, poor fits on single-well titrations, `plate.ic50_not_determined` for flat or
  step-like curves, no Z' (no positive-control role here).
""")


@folder("03b-platereader-bca", "platereader", "3-5", "Monash Bridges / Figshare 10.26180/32609382 (Pierce BCA plate)", "CC BY 4.0",
        "linear standard curve, LLOQ by recovery, outlier proposals",
        "line slope 0.9996, intercept 0.139; sample concentrations as the author's (within 0.04%)")
def build_bca(d, ans):
    src = PV / "agent_tasks/plate_bca"
    cp(src / "bca_lys_plate.csv", d / "bca_lys_plate.csv")
    cp(src / "bca_lys_map.csv", d / "bca_lys_map.csv")
    put(d / "experiment.md", """
# BCA protein assay: lysozyme and pepsin after ultrafiltration

One 96-well Pierce BCA plate, absorbance at 562 nm (`bca_lys_plate.csv`; each value is the mean of three reads of the
well). `bca_lys_map.csv` is the plate map: BSA standards STD_A-STD_I (2, 1.5, 1, 0.75, 0.5, 0.25, 0.125, 0.025 and 0
mg/mL; conc column; triplicate wells) and samples in triplicate (lysozyme and pepsin solutions after ultrafiltration
through different filters, the unfiltered solutions, and filter blanks). Samples were not diluted.

The lab fits a straight line through the mean absorbance of all nine standards, including the zero standard, with no
blank subtraction, and reads each sample's mean absorbance off that line.

Question: what is the protein concentration of each sample, and how much protein passed each filter?

Report `protein.csv` with columns `sample,conc,status` (conc in mg/mL) and any problems with the plate.
""")
    source_md(d, d.name, """
**Data.** Chen Q (2026), "Centrifuge ultrafiltration and BCA protein assay kit", Monash University (Bridges/Figshare),
doi:10.26180/32609382.v1, `250822_results.xlsx`, sheet 'lysozyme and pepsin'.

**Licence.** CC BY 4.0.

**What was done.** The author's per-well mean of the three instrument reads ('Average instrument triplicates') was
written as a 96-well grid and the plate map from the sheet's labels, values unchanged
(`eval/public_validation/platereader_public.py`; copied from `public-validation/agent_tasks/plate_bca/`).
""")
    f, rows = rows_where(RES / "platereader_public_bca.csv", lambda r: r["plate"] == "lysozyme and pepsin")
    write_rows(ans / "bca_author_vs_module.csv", f, rows)
    put(ans / "EXPECTED.md", """
# 03b-platereader-bca: expected result

The author's analysis sheet ('lys and pep analysis'): conc = (A562 - 0.139) / 0.9996 per well, ordinary least squares
through the 9 standard means including zero, no blank subtraction; mean per sample. `bca_author_vs_module.csv` lists
the author's concentration (`conc_published`) and BenchAnalyst's module-only value per sample.

- Module: slope 0.999623, intercept 0.139048; concentrations within 0.04% of the author's (median 0.01%).
- LLOQ by the recovery rule: 0.125 mg/mL (the 0.025 standard back-calculates far off). All samples are above it.
- Outlier proposals (not exclusions): B10 (V2 + lys), C12, E4, E5, E6 (a pepsin row reads high), G12.
""")


@folder("03c-platereader-dualluc", "platereader", "4-8", "Zenodo 7396253 (Loughran et al. NAR 2022), raw firefly/renilla RLU",
        "CC BY 4.0", "dual-luciferase ratios, per-construct paired controls, 6 replicate plates",
        "% readthrough per construct equal to the authors' workbook (max 0.036% apart)")
def build_dualluc(d, ans):
    src = PV / "agent_tasks/plate_dualluc"
    for p in sorted(src.glob("luc_*.csv")):
        cp(p, d / p.name)
    put(d / "experiment.md", """
# Dual-luciferase stop-codon readthrough, Figure 1 constructs

Six plates: three biological replicates each of two experiments (`luc_figure_1a_rep_<k>_*` and
`luc_figure_1b_rep_<k>_*`, k = 1-3). Each `*_reads.csv` gives raw firefly and renilla luminescence (RLU) per well;
`*_map.csv` gives the construct in each well (4 wells per construct). Constructs come in pairs: `<X> UGA` (firefly
behind a UGA stop codon) and `<X> UGG` (the same construct with a sense codon, the 100% control for `<X>`).

The lab's analysis: ratio = firefly / renilla per well (no background subtraction; all wells kept), mean ratio per
construct, % readthrough of `<X>` = mean ratio of `<X> UGA` / mean ratio of `<X> UGG` x 100, separately per plate.

Question: how much readthrough does each construct show, and how consistent are the three replicates?

Report `readthrough.csv` with columns `plate,construct,readthrough_pct` (plate = the file prefix without `luc_` and
`_reads.csv`, e.g. `figure_1a_rep_1`; construct = `<X>` without the codon), and any problems.
""")
    source_md(d, d.name, """
**Data.** Source data of Loughran G et al., Nucleic Acids Res 2022 (stop-codon readthrough), doi:10.1093/nar/gkac1180;
 Zenodo doi:10.5281/zenodo.7396253, workbook "Figure 1.xlsm" (sheets 'Figure 1a', 'Figure 1b').

**Licence.** CC BY 4.0.

**What was done.** Per replicate, the workbook's raw firefly and renilla RLU were written as a long reads table and a
plate map (values unchanged; `eval/public_validation/platereader_public.py`; copied from
`public-validation/agent_tasks/plate_dualluc/`).
""")
    shutil.copy2(RES / "platereader_public_luciferase_final.csv", ans / "readthrough_authors_vs_module.csv")
    put(ans / "EXPECTED.md", """
# 03c-platereader-dualluc: expected result

The authors' % readthrough is a live formula in their workbook (mean ratio UGA / mean ratio UGG x 100 per replicate).
`readthrough_authors_vs_module.csv`: per sheet and construct, the mean (and SD) over the three replicates from the
authors (`mean_published`) and from BenchAnalyst's module (`mean_benchanalyst`); rows 'Figure 1a' and 'Figure 1b' are
this folder.

- Figure 1a + 1b, 51 construct x replicate values: max relative difference 0.036% (r = 1.0000).
- The agent (PUBLIC-AGENT.md): identical to the module (max difference 0) once `pairs=` was available.
- Expected findings: `plate.outlier_wells` proposals and `plate.high_ratio_cv` on some plates; the authors kept every
  well, so the numbers above keep them too.
""")


# ------------------------------------------------------------------ 4. qPCR
@folder("04-qpcr-yuan2006", "qpcr", "4-8", "Yuan et al. 2006 (BMC Bioinformatics 7:85) Ct table, via CRAN `pcr`",
        "CC BY 2.0 (paper); GPL-3 (pcr package)", "ddCt with a two-group test, efficiency from dilution series, an unstable reference",
        "ddCt -0.6848 (95% CI -0.955 to -0.415), p < 0.0001")
def build_qpcr(d, ans):
    src = PV / "agent_tasks/qpcr_yuan2006"
    for n in ("yuan2006_results.csv", "yuan2006_std_control.csv", "yuan2006_std_treatment.csv"):
        cp(src / n, d / n)
    put(d / "experiment.md", """
# qPCR: MT7 in treated vs control Arabidopsis (Yuan 2006 run)

`yuan2006_results.csv` is the results table (QuantStudio layout) of Arabidopsis MT7 (target gene) and ubiquitin (UBQ,
reference gene) in control and treated plants. cDNA of each group was run at 10, 2, 0.4 and 0.08 ng/µL, three wells
each, for both genes. Each dilution x replicate row is one sample: samples are named `<group>_<ng/uL>_<replicate>`;
CON_* = control (12 samples), TRE_* = treatment (12 samples). For each sample the MT7 and UBQ wells of the same row
belong together.

`yuan2006_std_control.csv` and `yuan2006_std_treatment.csv` hold the same Cts as dilution series (task STANDARD,
quantity = ng/µL cDNA) for each group; the two `dummy` wells in each are placeholders, not data.

Reference gene: UBQ. Control group: CON.

Question: is MT7 expression different in treated plants, normalized to UBQ (two-group test on dCt = Ct MT7 - Ct UBQ;
ddCt = mean dCt treatment - mean dCt control)? Are both genes amplified efficiently in both groups?

Report `ddct.csv` with columns `comparison,ddct,ci_low,ci_high,p` (one row, `treatment vs control`, 95% CI) and
`efficiency.csv` with columns `group,target,efficiency_pct`, and any problems with the run.
""")
    source_md(d, d.name, """
**Data.** Yuan JS, Reed A, Chen F, Stewart CN Jr, "Statistical analysis of real-time PCR data", BMC Bioinformatics
2006;7:85 (CC BY 2.0), Table 1: Cts of MT7 and UBQ in control and treated plants, 4 cDNA dilutions x 3 wells. Taken
from the CSV copy in the CRAN package `pcr` (Ahmed M, Kim DR; `inst/extdata/ct4.csv`, GPL-3).

**Licence.** Paper CC BY 2.0; package GPL-3.

**What was done.** The paper gives a Ct table, not an instrument file. Each Ct became one row of a QuantStudio-style
results table (Well Position, Sample Name, Target Name, Task, CT, Quantity), values unchanged; wells numbered in table
order (the paper gives no plate positions). The standards files need one unknown beside the standards, hence the
`dummy` pair (`eval/public_validation/qpcr_public.py`; copied from `public-validation/agent_tasks/qpcr_yuan2006/`).
""")
    put(ans / "EXPECTED.md", """
# 04-qpcr-yuan2006: expected result

Published (Yuan et al. 2006): two-group t-test on dCt, ddCt = -0.6848, SE 0.1303, 95% CI (-0.955, -0.4147),
p < 0.0001; the dilution slopes of all four gene x group series "do not differ from -1" (log2 scale).

BenchAnalyst (module only, PUBLIC-VALIDATION.md section 1; the agent got the same, PUBLIC-AGENT.md):
- ddCt -0.6848, 95% CI (-0.9561, -0.4136) (Welch; the paper's pooled t gives the published CI), p = 3e-5.
- Efficiency MT7 / UBQ: control 94.1% / 96.0%, treated 104.2% / 100.4% (log2 slopes -1.045 / -1.030, -0.971 / -0.997).
- Findings: `qpcr.unstable_reference` (warn): UBQ mean Ct 23.29 in control vs 22.07 in treated, 1.22 Ct apart at the
  same nominal input; `qpcr.standard_curve_poor_fit` for MT7 in the control series (R² 0.979 < 0.98).
""")


# ------------------------------------------------------------------ 5. western blot
@folder("05-westernblot-licor", "westernblot", "5-10", "Pillai-Kastoori et al. 2020 (Mendeley vwcy56z5jh), LI-COR Odyssey scans",
        "CC BY 4.0", "NIR fluorescence blot, total-protein normalization across two scans (lane registration)",
        "normalized cPARP per sample as Image Studio's (module median 2.7% off; sample 9 = 3.10x)")
def build_wb(d, ans):
    src = PV / "agent_tasks/wb_licor_cparp_lot2"
    cp(src / "0000327_01_800.TIF", d / "0000327_01_800_cPARP.TIF")
    cp(src / "0000319_01_700.TIF", d / "0000319_01_700_REVERT.TIF")
    put(d / "experiment.md", """
# Western blot: cleaved PARP after etoposide, total-protein normalized (LI-COR Odyssey)

Two Odyssey CLx scans of one membrane (169 µm, 16-bit float TIFFs saved by Image Studio; NIR fluorescence, bright
bands on a dark background):
- `0000327_01_800_cPARP.TIF`: 800 nm channel, probed for cleaved PARP (cPARP, ~89 kDa);
- `0000319_01_700_REVERT.TIF`: the same membrane stained for total protein (REVERT, 700 nm), scanned separately, so the
  lanes are not at the same pixel positions as in the cPARP scan.

Lanes from the left: lane 1 Chameleon Duo marker, lane 2 empty, lanes 3-11 the nine samples (sample 1-9): lysates of
etoposide-treated cells in groups of three (samples 1-3, 4-6, 7-9). Loading control: total protein (REVERT).

The lab quantifies as Image Studio does: background = median of a 3-px border around each shape (left and right sides
for band boxes, top and bottom for whole-lane total-protein boxes).

Question: how does cPARP change across the sample groups once each lane is normalized to its total protein,
relative to the mean of samples 1-3?

Report `ratios.csv` with columns `sample,cparp,total_protein,normalized` and any problems with the blot.
""")
    source_md(d, d.name, """
**Data.** Pillai-Kastoori L, Schutz-Geschwender AR, Harford JA, "Data for: A systematic approach to quantitative Western
blot analysis", Mendeley Data V1, doi:10.17632/vwcy56z5jh.1 (the data of Anal Biochem 2020;593:113608): Image Studio
work folder "Lot#2 cPARP REV norm".

**Licence.** CC BY 4.0.

**What was done.** The two channel TIFFs exactly as Image Studio saved them (copied from
`public-validation/agent_tasks/wb_licor_cparp_lot2/`), with the stain added to Image Studio's file names
(`0000327_01_800.TIF` -> `0000327_01_800_cPARP.TIF`, `0000319_01_700.TIF` -> `0000319_01_700_REVERT.TIF`) so the
start sheet names the target. Image Studio's own shape quantification (`_shape.txt`) is not
included here.
""")
    f, rows = rows_where(RES / "westernblot_tp_normalization.csv", lambda r: r["lot"] == "Lot#2")
    write_rows(ans / "image_studio_vs_module_lot2.csv", f, rows)
    put(ans / "EXPECTED.md", """
# 05-westernblot-licor: expected result

Reference: the authors' Image Studio values (cPARP Signal / REVERT lane Signal, relative to samples 1-3), from the work
folder's `_shape.txt`. `image_studio_vs_module_lot2.csv`: per sample lane, total protein and the normalized value from
Image Studio (`*_image_studio`) and from BenchAnalyst's module (`*_module`), for automatic band rows and the authors' row
span.

- Module and agent (PUBLIC-AGENT.md, round 4): normalized cPARP median 2.7%, max 7.5% from Image Studio, r 0.9988,
  all 9 samples kept, sample 9 at 3.10x. cPARP band signals alone: fold median 5.8% off, r 0.9996.
- The trap: the REVERT scan is narrower and offset (registration dx about -42 px, lane pitch ~28 px). Lanes found on
  the REVERT image itself sit one lane over; `wb_total_protein(register=true)` registers the cPARP lanes onto it, and
  `wb.tp_lane_mismatch` / `wb.tp_factor_extreme` block the misregistered result.
""")


# ------------------------------------------------------------------ 6. IF 2-D
@folder("06-if-bbbc013", "if", "8-15", "BBBC013 v1 (Broad Bioimage Benchmark Collection), FKHR-GFP translocation, 48 wells",
        "CC BY 3.0", "nuclear segmentation, nuclear/cytoplasmic ratio per well, Z', dose-response EC50",
        "Z' ~0.74 (module; CellProfiler's published Z' 0.94); EC50 ~12 nM (module; none published)")
def build_if(d, ans):
    from PIL import Image
    import numpy as np
    src = PV / "agent_tasks/if_bbbc013_wortmannin"
    n_rgb = 0
    for p in sorted(src.glob("Channel*.BMP")):
        with Image.open(p) as im:
            a = np.asarray(im)
            if a.ndim == 3:
                if not (np.array_equal(a[..., 0], a[..., 1]) and np.array_equal(a[..., 0], a[..., 2])):
                    raise ValueError(f"{p.name}: colour BMP, not grey")
                a, n_rgb = a[..., 0], n_rgb + 1
            Image.fromarray(a).save(d / (p.stem + ".tif"))
    put(d / "experiment.md", f"""
# FKHR-GFP nuclear translocation under wortmannin (immunofluorescence, BBBC013)

U2OS cells stably expressing FKHR-EGFP, fixed 1 h after drug addition and stained with DRAQ5 (nuclei); one 640 x 640
field per well (IN Cell Analyzer 3000, 8-bit). Files are named `Channel<k>-<index>-<row>-<column>.tif`: `Channel1` =
FKHR-GFP, `Channel2` = DRAQ5; the well is `<row><column>` (e.g. `Channel1-13-B-01.tif` is well B1).

These are rows A-D of a 96-well plate (48 wells), all treated with wortmannin:
- column 1: no drug (negative control);
- column 2: no drug (not a control; report it but leave it out of Z' and the fit);
- columns 3-11: wortmannin 0.98, 1.95, 3.91, 7.81, 15.63, 31.25, 62.5, 125, 250 nM;
- column 12: 150 nM wortmannin (positive control).
PI3K inhibition moves FKHR from the cytoplasm into the nucleus.

Question: how far does wortmannin move FKHR-GFP into the nucleus, at what concentration (EC50), and is the assay window
good enough for screening (Z' between column 1 and column 12)?

Segment nuclei on DRAQ5 and measure per cell the nuclear / cytoplasmic FKHR-GFP intensity ratio; summarize each well as
the median over its cells. Report `wells.csv` with columns `well,cells,nuc_cyto_ratio` and `summary.csv` with columns
`quantity,value` (rows `zprime` and `ec50_nM`), and any problems.
""")
    source_md(d, d.name, f"""
**Data.** BBBC013 v1, "Human U2OS cells cytoplasm-nucleus translocation" (Broad Bioimage Benchmark Collection,
https://bbbc.broadinstitute.org/BBBC013; images courtesy of Ilya Ravkin; Ljosa V, Sokolnicki KL, Carpenter AE,
Nat Methods 2012;9:637). `BBBC013_v1_images_bmp.zip`, plate map `BBBC013_v1_platemap_all.txt`.

**Licence.** CC BY 3.0.

**What was done.** The 48 wortmannin wells (rows A-D) of the 96-well plate, both channels (96 files). BBBC013 ships
8-bit BMPs; BenchAnalyst's folder detection does not read `.bmp` (detect.py lists TIFF/PNG/JPEG only), so each BMP was
saved as an uncompressed TIFF with the same name and the same pixel values ({n_rgb} of the BMPs were stored as RGB
with three identical channels and became one grey channel). Nothing cropped or scaled.
""")
    f, rows = rows_where(RES / "if_bbbc013_v2_per_well.csv", lambda r: r["well"][0] in "ABCD")
    write_rows(ans / "module_per_well_rows_A-D.csv", f, rows)
    cp(PV / "if/bbbc013/BBBC013_v1_platemap_all.txt", ans / "BBBC013_v1_platemap_all.txt")
    put(ans / "EXPECTED.md", """
# 06-if-bbbc013: expected result

- Published (BBBC013 page, CellProfiler): Z' 0.94 for the wortmannin rows (0.91 for both drugs). No EC50 is published.
- BenchAnalyst, module only (PUBLIC-VALIDATION.md 4b) and the agent (PUBLIC-AGENT.md): per-well ratio Spearman 1.0
  between agent and module, Z' 0.742, EC50 12.3-12.4 nM (95% CI 11.2-13.8), R² 0.97-0.98.
  `module_per_well_rows_A-D.csv`: cells and ratio per well from the module run (ratio_ff = with flat-field
  correction; the agent runs used no flat-field correction, `ratio_noff`).
- The gap to 0.94 is the segmentation and readout, not the agent; flat-field correction does not close it.
- Expected findings: fluorescence fields where the GFP sits in the nuclei after translocation (`ihc.sparse_field`, info).
""")


# ------------------------------------------------------------------ 7. 3-D z-stacks
@folder("07-zstack-bbbc024", "ihc3d", "6-10", "BBBC024 v1 (synthetic 3-D HL60 nuclei, high SNR), 6 stacks", "CC BY 3.0",
        "3-D segmentation of touching nuclei (watershed), counts and volumes, voxel size from the sheet",
        "20 nuclei in every stack (module-only counts in demo-real-answers; volumes ~4% small)")
def build_zstack(d, ans):
    import numpy as np
    import tifffile
    from PIL import Image
    picks = [("dispersed", "c00", i) for i in (0, 1, 2)] + [("clustered", "c50", i) for i in (0, 1, 2)]
    rows = []
    for k, (group, subset, i) in enumerate(picks):
        src = PV / f"ihc3d_bbbc024/raw/{subset}/image-final_{i:04d}.tif"
        with Image.open(src) as im:
            planes = []
            for z in range(im.n_frames):
                im.seek(z)
                planes.append(np.array(im))
        a = np.stack(planes)
        name = f"{group}_{(i % 3) + 1:02d}.ome.tif"
        tifffile.imwrite(d / name, a, ome=True, compression="zlib",
                         metadata={"axes": "ZYX", "PhysicalSizeX": 0.123806, "PhysicalSizeXUnit": "µm",
                                   "PhysicalSizeY": 0.123806, "PhysicalSizeYUnit": "µm",
                                   "PhysicalSizeZ": 0.123806, "PhysicalSizeZUnit": "µm"})
        rows.append({"file": name, "bbbc024_subset": subset, "bbbc024_image": f"{i:04d}", "true_nuclei": 20})
    put(d / "experiment.md", """
# HL60 nuclei in 3-D: dispersed vs clustered preparations (BBBC024)

Six z-stacks of stained HL60 cell nuclei, one field each, from a confocal set-up (Zeiss 63x/1.40 oil objective,
confocal unit, CCD camera), one channel (nuclear stain). The stacks were made with a simulation of that microscope
(a "virtual microscope"), so they look like real confocal stacks but every nucleus is known.
- dispersed_01, dispersed_02, dispersed_03: a preparation in which the nuclei lie apart;
- clustered_01, clustered_02, clustered_03: a preparation in which about half of the nuclei touch in clusters.

Voxel size: 0.124 µm in x, y and z (isotropic; also in the OME metadata). HL60 nuclei are about 8-10 µm across.

Question: how many nuclei does each stack hold, how large are they, and does clustering change the counts?

Report nuclei per stack and their mean volume (µm³) per stack in `summary.csv`, and say how touching nuclei were split.
""")
    source_md(d, d.name, """
**Data.** BBBC024 v1, "3D HL60 cell line (synthetic data)" (Broad Bioimage Benchmark Collection,
https://bbbc.broadinstitute.org/BBBC024; Svoboda D, Kozubek M, Stejskal S, "Generation of digital phantoms of cell
nuclei and simulation of image formation in 3D image cytometry", Cytometry A 2009;75A:494-509). High-SNR subsets c00
(no clustering) and c50 (50% of nuclei clustered), images 0000-0002 of each.

**Licence.** CC BY 3.0.

**What was done.** BBBC024 ships each stack as an LZW multi-page TIFF with no axis metadata, which BenchAnalyst
refuses ("the file does not say what its 129 pages are"). Each stack was rewritten as an OME-TIFF with axes ZYX and the
voxel size from the dataset's ICS headers (0.123806 µm), zlib-compressed, uint16 values unchanged (129 x 565 x 807).
Renamed by preparation: c00 -> dispersed_01-03, c50 -> clustered_01-03 (the mapping is kept with the expected results).
""")
    f, mod = rows_where(RES / "ihc3d_bbbc024.csv", lambda r: r["image"] in ("0000", "0001", "0002"))
    for r in rows:
        m = next((x for x in mod if x["subset"] == r["bbbc024_subset"] and x["image"] == r["bbbc024_image"]), {})
        r.update({"module_found": m.get("predicted"), "module_f1_iou50": m.get("f1_iou50"),
                  "module_volume_err_median": m.get("volume_err_median")})
    write_rows(ans / "stacks_truth_and_module.csv", list(rows[0]), rows)
    found = ", ".join(f"{r['file'].split('.')[0]} {r['module_found']}" for r in rows)
    put(ans / "EXPECTED.md", f"""
# 07-zstack-bbbc024: expected result

Truth: every BBBC024 stack holds exactly 20 nuclei (ground-truth label stacks in
`~/Code/cs2680-scratch/public-validation/ihc3d_bbbc024/` zips `*_foreground.zip`; not copied, they are images).
`stacks_truth_and_module.csv` maps each file to its BBBC024 image and gives the module-only result
(PUBLIC-VALIDATION.md section 5, nucleus diameter 9 µm, voxel 0.123806 µm) found: {found}; volumes about 4%
smaller than the phantoms (the half-maximum boundary of a blurred object lies just
inside it).

Over all 60 stacks: 600/600 (dispersed) and 599/600 (clustered). A plain Otsu threshold with connected components
miscounts by ~11 nuclei per clustered stack, so the clustered stacks test the watershed split. Runtime ~33 s per stack.
""")
    return {"expected": f"20 nuclei in every stack; module-only found {found}"}


# ------------------------------------------------------------------ 8. scRNA-seq
@folder("08-scrna-bal-lung", "scrna", "8-15", "CELLxGENE: pediatric BAL, CF vs non-CF (dataset 2dc198e1)", "CC BY 4.0",
        "QC, clustering, annotation without author labels, proportions by disease",
        "10 author cell types (in demo-real-answers); compare your labels per cell")
def build_scrna(d, ans):
    import anndata
    import pandas as pd
    src = BD / "task_scrna_bal_lung/bal_lung.h5ad"
    a = anndata.read_h5ad(src, backed="r")
    bad = [c for c in a.obs.columns if re.search(r"cell_?type|ontology|annotation|cluster|leiden|louvain", c, re.I)]
    if bad:
        raise ValueError(f"author labels in obs: {bad}")
    donors = a.obs.groupby("disease", observed=True)["donor_id"].nunique().to_dict()
    cells = a.obs["disease"].value_counts().to_dict()
    obs = a.obs[["donor_id", "disease"]].copy()
    n_cells, n_genes = a.n_obs, a.n_vars
    a.file.close()
    cp(src, d / "bal_lung.h5ad")
    put(d / "experiment.md", f"""
# Bronchoalveolar lavage cells in children with cystic fibrosis vs controls (scRNA-seq)

`bal_lung.h5ad`: {n_cells:,} cells x {n_genes:,} genes from bronchoalveolar lavage (BAL) of children,
10x Genomics 3' v3. `X` holds raw UMI counts; gene symbols are the variable names. `obs` has `donor_id`, `sex`,
`disease`, `development_stage`, `tissue` and `assay`. Samples are the `donor_id` column, one per child.

Conditions (`disease`): cystic fibrosis, {donors.get('cystic fibrosis', '?')} children
({cells.get('cystic fibrosis', 0):,} cells); normal (non-CF controls), {donors.get('normal', '?')} children
({cells.get('normal', 0):,} cells).

Question: which cell types are in the lavage, and do their proportions differ between children with CF and controls?

Report cell types for every cell in `cell_labels.csv` (columns `cell_id,cell_type`; cells removed in QC get
`removed`) and proportions per donor in `proportions.csv` (columns `donor_id,cell_type,pct_of_cells`), with the marker
genes behind each type.
""")
    source_md(d, d.name, """
**Data.** CELLxGENE Discover, collection "Single cell RNA sequencing of pediatric bronchoalveolar lavage"
(30704a65-1b50-409b-9cf6-1f26bf644c99), dataset "Epithelial and immune cells - Bronchoalveolar lavage from paediatric
cystic fibrosis (CF) and non-CF control participants" (dataset 2dc198e1-e0a6-4e88-b7a3-4b66be7e4a4a, version
19d50d93-ffdd-4122-bfbd-25e0c6dd6531; the collection page names the paper).

**Licence.** CC BY 4.0 (CELLxGENE Discover data).

**What was done.** The benchmark builder (`eval/`, round-1 scRNA set `bal_lung`, not a round-3 set) kept raw counts and
donor/sample metadata only: author cell types, ontology terms and embeddings were dropped from `obs`/`obsm`; copied
from `benchanalyst-data/task_scrna_bal_lung/` (sha256 in that folder's SOURCES.md). Checked again here: no obs column
named like a cell type, annotation or cluster.
""")
    lab = pd.read_csv(BD / "labels/bal_lung_celltypes.csv")
    shutil.copy2(BD / "labels/bal_lung_celltypes.csv", ans / "bal_lung_author_celltypes.csv")
    key = lab.columns[0]
    obs = obs.reset_index().rename(columns={obs.index.name or "index": key})
    m = obs.merge(lab, on=key, how="left")
    ct = [c for c in lab.columns if c != key][0]
    tab = (m.groupby(["disease", ct], observed=True).size().unstack(0, fill_value=0))
    pct = (100 * tab / tab.sum()).round(1)
    pct.to_csv(ans / "author_celltype_pct_by_disease.csv")
    lines = "\n".join(f"| {i} | {int(tab.loc[i].sum())} | " + " | ".join(f"{pct.loc[i, c]}" for c in pct.columns) + " |"
                      for i in tab.index)
    put(ans / "EXPECTED.md", f"""
# 08-scrna-bal-lung: expected result

Truth: the authors' cell types from CELLxGENE (`bal_lung_author_celltypes.csv`, one row per cell; the obs names of the
h5ad are the cell ids). Pooled share of cells per type and disease (`author_celltype_pct_by_disease.csv`; pooled
over cells, not averaged per donor):

| author cell type | cells | % of {' | % of '.join(pct.columns)} |
|---|---|{'---|' * len(pct.columns)}
{lines}

Compare your `cell_labels.csv` with these per cell (the benchmark scores the adjusted Rand index and per-type
agreement; BenchAnalyst's round-1 runs are in `eval/results/`).
""")


# ------------------------------------------------------------------ 9. survival
@folder("09-survival-lung", "survival", "3-6", "R `survival` 3.8-13 `lung` (NCCTG advanced lung cancer)", "LGPL (>= 2)",
        "Kaplan-Meier, medians with CI, log-rank, Cox HR; R's status coding 1/2",
        "log-rank chi-sq 10.3 (p 0.0013); HR female vs male 0.588; medians 270 vs 426 days")
def build_survival(d, ans):
    cp(SCR / "public-survival/csv/lung.csv", d / "lung.csv")
    put(d / "experiment.md", """
# Survival in advanced lung cancer, women vs men (NCCTG lung cancer trial)

`lung.csv`: 228 patients with advanced lung cancer from the North Central Cancer Treatment Group, one row per patient.
Columns: inst (institution code), time (survival time in days), status (1 = censored, 2 = dead), age (years), sex
(1 = male, 2 = female), ph.ecog (ECOG performance score by the physician, 0 = good to 5 = dead), ph.karno and pat.karno
(Karnofsky score by physician and patient), meal.cal (calories at meals), wt.loss (weight loss in the last six months,
pounds). Some covariates are missing.

Groups: sex (1 = male, 2 = female); control group: male.

Question: do women with advanced lung cancer survive longer than men?

Report median survival per sex with its 95% CI in `medians.csv`, the log-rank test, and the hazard ratio of women vs men
from a Cox model in `hazard_ratios.csv`; say whether the hazards look proportional.
""")
    source_md(d, d.name, """
**Data.** `lung` from the R package `survival` 3.8-13 (Therneau T; data from Loprinzi CL et al., J Clin Oncol
1994;12:601-607), https://cran.r-project.org/src/contrib/survival_3.8-13.tar.gz, `data/cancer.rda`.

**Licence.** LGPL (>= 2) (the package).

**What was done.** `data/cancer.rda` read with the Python `rdata` package and written as CSV, values unchanged
(`~/Code/cs2680-scratch/public-survival/csv/lung.csv`; checked value by value by `eval/public_validation/survival_r.py`).
The table has no patient id column (R's `lung` has none); nothing added.

**Tumour growth.** No openly licensed public tumour-growth table was found that could be downloaded here (Dryad's CC0
xenograft records refuse automated downloads; the TumGrowth examples carry no licence), so there is no tumour-growth
folder.
""")
    shutil.copy2(RES / "survival_r.csv", ans / "r_vs_benchanalyst.csv")
    put(ans / "EXPECTED.md", """
# 09-survival-lung: expected result

R's printed output (survival 3.8-13; lung by sex as printed in R and Zabor's tutorial):

| quantity | R | BenchAnalyst (module) |
|---|---|---|
| log-rank by sex, chi-square (1 df) | 10.3 (p 0.0013) | 10.33 (p 0.00131) |
| observed / expected deaths, male / female | 112 / 91.6, 53 / 73.4 | 112 / 91.58, 53 / 73.42 |
| Cox ~ sex: coef, HR (female vs male), SE, p | -0.531, 0.588, 0.1672, 0.00149 | -0.5310, 0.5880, 0.1672, 0.00149 |
| KM median (95% CI), male | 270 (212-310) days | 270 (212-310) |
| KM median (95% CI), female | 426 (348-550) days | 426 (348-550) |

All 49 compared values agree at R's precision (`r_vs_benchanalyst.csv`, PUBLIC-VALIDATION.md section 6). Status is
coded 1/2 as in R; BenchAnalyst reads it as R does and says so (info finding). Proportional hazards: cox.zph on
~ age + sex + wt.loss gives sex chi-square 2.5489 (not significant).
""")


# ------------------------------------------------------------------ 10. calcium imaging
CA_CROP = (256, 512, 0, 256)     # rows y0:y1, columns x0:x1 of the 512 x 512 field
CA_FRAMES = 1800


@folder("10-calcium-neurofinder", "calcium", "5-10", "Neurofinder 00.00 (Svoboda Lab, Janelia), 256x256 crop, 1,800 frames",
        "no licence stated (challenge data; local use, not redistributed)",
        "motion correction, ROI detection on dense in vivo two-photon data, traces and events",
        "annotated cells in the crop listed in demo-real-answers; expect recall ~0.2-0.3 (a known weak spot)")
def build_calcium(d, ans):
    import numpy as np
    import tifffile
    src = SCR / "public-calcium/nf0000/neurofinder.00.00.ome.tif"
    y0, y1, x0, x1 = CA_CROP
    mm = tifffile.memmap(src)
    out = d / "nf0000_vS1_crop.ome.tif"
    w = tifffile.memmap(out, shape=(CA_FRAMES, y1 - y0, x1 - x0), dtype=mm.dtype, ome=True,
                        metadata={"axes": "TYX", "PhysicalSizeX": 1 / 1.15, "PhysicalSizeXUnit": "µm",
                                  "PhysicalSizeY": 1 / 1.15, "PhysicalSizeYUnit": "µm",
                                  "TimeIncrement": 1 / 7, "TimeIncrementUnit": "s"})
    for t0 in range(0, CA_FRAMES, 200):
        w[t0:t0 + 200] = mm[t0:t0 + 200, y0:y1, x0:x1]
    w.flush()
    del w, mm
    put(d / "experiment.md", f"""
# Spontaneous activity in mouse barrel cortex (two-photon GCaMP6s, Neurofinder 00.00)

One movie, `nf0000_vS1_crop.ome.tif`: awake head-fixed mouse doing a pole-detection task, primary somatosensory
(barrel) cortex vS1, 196 µm deep, neurons expressing GCaMP6s, two-photon raster scanning at 7 Hz, 1.15 px per µm
(0.87 µm per pixel). This is a {x1 - x0} x {y1 - y0} px crop (rows {y0}-{y1 - 1}, columns {x0}-{x1 - 1} of the 512 x 512
field) and the first {CA_FRAMES:,} frames ({CA_FRAMES / 7 / 60:.1f} min). No stimulus or behaviour times are given here.

Indicator: GCaMP6s. Frame rate: 7 Hz. Pixel size: 0.87 µm. Cell (soma) diameter: about 12 µm.

Question: how many cells in this field are active, and how active are they?

Report the ROIs found, and the event rate (events/min), % active cells and event amplitude (ΔF/F) in `summary.csv`.
""")
    source_md(d, d.name, f"""
**Data.** Neurofinder training set 00.00 (CodeNeuro Neurofinder challenge, http://neurofinder.codeneuro.org/; data
from the Svoboda Lab, Janelia Research Campus, contributor Simon Peron; recording an229716_2013_12_01_fov_04002).

**Licence.** None stated in the challenge repository (the evaluation code `neurofinder-python` is MIT). The data are
credited to the contributing lab; this copy is for local testing only and is not redistributed.

**What was done.** The challenge zip (a folder of per-frame TIFFs) had been converted once to a single uncompressed
OME-TIFF (TYX, 3,024 frames, 512 x 512, uint16; `~/Code/cs2680-scratch/public-calcium/nf0000/`). This folder holds a
crop of it, values unchanged: rows {y0}-{y1 - 1}, columns {x0}-{x1 - 1} (the quadrant where BenchAnalyst found the
most annotated cells in validation) and frames 0-{CA_FRAMES - 1}, to stay under 300 MB. The movie's 61 blank frames
(2179-2240) fall outside the crop. Uncompressed so the app can memory-map it.
""")
    regions = json.loads((SCR / "public-calcium/nf0000/regions.json").read_text())
    inside = []
    for r in regions:
        c = np.asarray(r["coordinates"], int)
        cy, cx = c[:, 0].mean(), c[:, 1].mean()
        if y0 <= cy < y1 and x0 <= cx < x1:
            inside.append({"id": r["id"], "centroid_row": round(cy - y0, 1), "centroid_col": round(cx - x0, 1),
                           "coordinates": [[int(a) - y0, int(b) - x0] for a, b in c
                                           if y0 <= a < y1 and x0 <= b < x1]})
    (ans / "annotated_regions_in_crop.json").write_text(json.dumps(inside))
    write_rows(ans / "annotated_centroids_in_crop.csv", ["id", "centroid_row", "centroid_col"],
               [{k: r[k] for k in ("id", "centroid_row", "centroid_col")} for r in inside])
    put(ans / "EXPECTED.md", f"""
# 10-calcium-neurofinder: expected result

Truth: the challenge's manual annotations. {len(inside)} of the 330 annotated regions have their centroid in this crop
(`annotated_centroids_in_crop.csv`, `annotated_regions_in_crop.json`; coordinates as [row, column] in the crop).
Annotations mark cells, not activity: many are weakly active or silent in a given stretch of recording.

BenchAnalyst module (PUBLIC-VALIDATION.md section 7), same quadrant over all 3,024 frames: 95 annotated, 48 ROIs
found (correlation method), 26 matched within 5 px (recall ~0.27, precision ~0.54); about half of the ROIs are flagged
as not cell-like. With 1,800 frames expect somewhat fewer. Largest motion shift ~2-6 px. This is a known weak spot
(dedicated tools such as suite2p/CaImAn do better on dense in vivo data); the review card is where to judge ROIs.
""")


# ------------------------------------------------------------------ 11. multiplex
@folder("11-multiplex-drlumi", "multiplex", "5-10", "drLumi paper plate (PLOS ONE 2017, S1 file), xPONENT 3.1, 30-plex", "CC BY 4.0",
        "xPONENT reader, 30 5PL/4PL curves, LLOQ/ULOQ, censoring",
        "xPONENT's own concentrations are in the file's Result block; module within 20% for 88% of samples")
def build_multiplex(d, ans):
    cp(SCR / "public-multiplex/plos-drlumi-s1/pone.0187901.s001.csv", d / "plate_1_xponent.csv")
    put(d / "experiment.md", """
# Cytokines by Luminex: 30-plex bead assay, plate 1 (xPONENT export)

One 96-well plate of an Invitrogen human cytokine 30-plex magnetic bead kit (MagPlex microspheres), read on a Luminex
LX100/LX200 with xPONENT 3.1 (batch plate_1, 28 Feb 2014). `plate_1_xponent.csv` is the xPONENT batch export as
written by the instrument: per well and analyte the median fluorescence, net MFI, bead counts, and the standard and
control expected concentrations.

Standards: 16 standards, as listed in the file (Standard1 = highest), with the kit's expected concentrations in the
file. Three kit controls. Samples were run at a 1:2 dilution.

Question: which cytokines can be quantified, and which samples are below or above the range of the standards?

Report each sample's concentration of every analyte in `cytokines.csv` (one row per sample and analyte, with the
status: in range, <LLOQ or >ULOQ), and any analytes whose curves cannot be trusted.
""")
    source_md(d, d.name, """
**Data.** S1 file of Sanz H, Aponte JJ, Harezlak J, et al., "drLumi: An open-source package to manage data, calibrate,
and conduct quality control of multiplex bead-based immunoassays data analysis", PLOS ONE 2017;12:e0187901
(doi:10.1371/journal.pone.0187901.s001); byte-identical to `inst/extdata/plate1.csv` of the drLumi R package.

**Licence.** CC BY 4.0 (PLOS).

**What was done.** Nothing: the xPONENT 3.1 CSV as published, renamed from `pone.0187901.s001.csv`. Like every
xPONENT export it also carries xPONENT's own fit and results (blocks Result, Avg Result, Analysis Coefficients);
BenchAnalyst fits its own curves from the Median / Net MFI blocks.
""")
    put(ans / "EXPECTED.md", """
# 11-multiplex-drlumi: expected result

Reference: xPONENT's own concentrations, in the export's `Result` / `Avg Result` blocks (5PL coefficients in `Analysis
Coefficients`). Module-only comparison (PUBLIC-VALIDATION.md section 8, defaults: model auto, recovery 70-130%, CV 20%,
50 beads):

- Net MFI equal to the file's in 2880/2880 wells x analytes; xPONENT's Result reproduced from its coefficients 2580/2580.
- 30/30 analytes quantified; of 1,471 sample pairs where both report a number inside xPONENT's standards: 66.5% within
  10%, 88.3% within 20%, median ratio ours / xPONENT 1.026.
- Every sample xPONENT censored ("<"): `<LLOQ` here too (186/186). BenchAnalyst's range is narrower (it also needs
  replicate back-calculations to agree within 20%), so 367 sample values that xPONENT reports inside its standards come
  back `<LLOQ`/`>ULOQ` here: fewer numbers, never more.
""")


# ------------------------------------------------------------------ 12. DNA gel
@folder("12-gel-gelgenie", "gel", "3-6", "GelGenie quantitation gels (Zenodo 14641949), gel 0_Thermo", "CC BY 4.0",
        "lane finding, ladder recognition, sizing against two edge ladders on a gel with a smile",
        "the bands' true sizes are known (see demo-real-answers); module median error ~1%, 98% within 10% on this gel")
def build_gel(d, ans):
    import numpy as np
    from PIL import Image
    src = SCR / "public-gel/gelgenie-quantitation-ladder-gels/extracted/quantitation_ladder_gels/images/0_Thermo.tif"
    with Image.open(src) as im:
        a = np.asarray(im)
    Image.fromarray(a).save(d / "gel_0_Thermo.tif")          # uncompressed; same 8-bit pixels
    with Image.open(d / "gel_0_Thermo.tif") as im:
        if not np.array_equal(np.asarray(im), a):
            raise ValueError("gel TIFF changed when re-saved")
    put(d / "experiment.md", """
# Agarose gel: sizing DNA fragments against the 1 Kb Plus ladder

One 1% TAE agarose gel (40 mL, SYBR Safe or GelRed), run for at least 1 h, imaged on a UVP BioDoc-It imager
(grayscale, 8-bit): `gel_0_Thermo.tif`. Fourteen wells; the wells at both ends are empty, so 12 lanes are loaded.

Ladder: Invitrogen 1 Kb Plus DNA Ladder (Thermo Fisher 10787018), in loaded lanes 1 and 12 (the outermost loaded
lanes, counting loaded lanes from the left).
Lanes 2-11: DNA samples to size, loaded in different amounts.

Question: what size is each band in lanes 2-11, and how sure is each size?

Report every band of lanes 2-11 with its size in bp (and the uncertainty) in `bands.csv` with columns
`lane,band,size_bp`, and any lanes that run unevenly.
""")
    source_md(d, d.name, """
**Data.** Gel `0_Thermo.tif` from "Segmented Gel Electrophoresis Images used for Training GelGenie Models", Zenodo
doi:10.5281/zenodo.14641949 (v3), `quantitation_ladder_gels.zip`; Aquilina M et al., "GelGenie: an AI-powered
framework for gel electrophoresis image analysis", Nat Commun 2025;16:4087 (doi:10.1038/s41467-025-59189-0).

**Licence.** CC BY 4.0 (Matthew Aquilina and colleagues, Dunn Lab, University of Edinburgh).

**What was done.** The raw 1360 x 1024 8-bit imager TIFF, renamed from `0_Thermo.tif` to `gel_0_Thermo.tif` (the
file name says it is a gel) and re-saved without LZW compression, pixel values identical: the gel module reads LZW
TIFFs (Pillow fallback), but the shell's Raw data preview needs `imagecodecs` for LZW, which is not installed. The
dataset's hand-drawn band masks are not included.
""")
    sizes = [15000, 10000, 8000, 7000, 6000, 5000, 4000, 3000, 2000, 1500, 1000, 850, 650, 500, 400, 300, 200, 100]
    put(ans / "EXPECTED.md", f"""
# 12-gel-gelgenie: expected result

Truth: every loaded lane of this gel holds the same Invitrogen 1 Kb Plus DNA Ladder (10787018), in different amounts
(GelGenie Methods: "All lanes were loaded with either Quick-Load Purple 1 Kb Plus DNA Ladder (NEB) or 1 Kb Plus DNA
Ladder (ThermoFisher)"; the `_Thermo` suffix names the ladder). So the "samples" in lanes 2-11 should come out as the
ladder's 18 bands, top to bottom: {", ".join(f"{s:,}" for s in sizes)} bp (1,500 bp is the bright reference band).
The 6th loaded lane looks different from its neighbours (visible in the image).

BenchAnalyst module on this gel (PUBLIC-VALIDATION.md section 9, no lane count or ladder lanes given): 14 lanes found,
12 recognised as the ladder; 174 bands sized against the two edge ladders, 98.3% within 10% of the true size, median
error 1.04%. Small fragments (100-500 bp) are sized least well. Expected findings: `gel.non_quantitative` (8-bit),
`gel.smile_in_bands`, `gel.out_of_range_band`.
""")


# ------------------------------------------------------------------ 13. bulk RNA-seq
@folder("13-bulkrna-pasilla", "bulkrna", "4-8", "pasilla (Brooks et al. 2011; Bioconductor `pasilla` 1.42.0)", "LGPL (package)",
        "count-table QC, a sample sheet whose names differ from the columns, a batch-like covariate, DE",
        "DESeq2: 1,069 genes at padj < 0.1 (533 up, 536 down); the knocked-down gene pasilla strongly down")
def build_bulk(d, ans):
    src = SCR / "public-omics/pasilla"
    cp(src / "pasilla_gene_counts.tsv", d / "pasilla_gene_counts.tsv")
    cp(src / "pasilla_sample_annotation.csv", d / "pasilla_sample_annotation.csv")
    put(d / "experiment.md", """
# Bulk RNA-seq: pasilla knockdown in Drosophila S2-DRSC cells

`pasilla_gene_counts.tsv`: read counts per gene (FlyBase gene ids, 14,599 genes) for seven samples of Drosophila
melanogaster S2-DRSC cells: untreated1-untreated4 (control) and treated1-treated3 (RNAi knockdown of pasilla).
`pasilla_sample_annotation.csv` is the sample sheet that came with the counts: condition, library type (single-read or
paired-end), number of lanes, reads. Its `file` names carry an extra `fb` suffix (treated1fb = column treated1).

Organism: Drosophila melanogaster. Comparison: treated (pasilla knockdown) vs untreated; the library type
(single-read vs paired-end) differs between samples and may need to be in the model.

Question: which genes change when pasilla is knocked down?

Report differential expression (FDR 0.1 and 0.05) in `de_results.csv`, and whether the samples group by condition.
""")
    source_md(d, d.name, """
**Data.** Brooks AN, Yang L, Duff MO, Hansen KD, Park JW, Dudoit S, Brenner SE, Graveley BR, "Conservation of an RNA
regulatory map between Drosophila and mammals", Genome Res 2011;21:193-202 (GEO GSE18508). Counts and sample sheet from
the Bioconductor data package `pasilla` 1.42.0 (https://bioconductor.org/packages/3.24/data/experiment/src/contrib/
pasilla_1.42.0.tar.gz), byte-identical to the copies DESeq2 ships in `inst/extdata`.

**Licence.** LGPL (the package).

**What was done.** Nothing: both files as the package delivers them.
""")
    put(ans / "EXPECTED.md", """
# 13-bulkrna-pasilla: expected result

DESeq2 vignette (DESeq2 1.54.0): `keep <- rowSums(counts >= 10) >= 3` leaves 8,148 genes; `results(dds)` for
`~ condition` (treated vs untreated): padj < 0.1: 533 up, 536 down (1,069); alpha 0.05: 416 up, 437 down (853); no
Cook's outliers. The knocked-down gene pasilla (ps, FBgn0261552) should be among the most strongly down-regulated.

BenchAnalyst (PUBLIC-VALIDATION.md section 10): its NB GLM on the vignette's filter gives 1,171 at padj < 0.1 and 938 at
0.05 (size factors identical; log2FC of 8 of 10 printed genes within 0.0002; ~10% more calls, lower dispersions for
low-count genes). Its default path (filterByExpr 7,919 genes, TMM, limma-voom): 971 genes at FDR < 0.1, 98.7% of them
also called by the NB GLM. With `~ type + condition` the log2FC of the printed genes stay within 0.0005 for most.
""")


# ------------------------------------------------------------------ 14. proteomics
@folder("14-proteomics-hye", "proteomics", "5-10", "MaxDIA SCIEX TripleTOF HYE benchmark (PRIDE PXD022589), MaxQuant proteinGroups.txt",
        "CC0 (PRIDE)", "MaxQuant table, contaminants/decoys, missingness, limma DE, species from protein names",
        "known mixing ratios (in demo-real-answers); module medians within 0.04 log2 of them")
def build_prot(d, ans):
    src = SCR / "public-omics/hye/maxdia_PXD022589_SCIEX-HYE_library_mode"
    cp(src / "proteinGroups.txt", d / "proteinGroups.txt")
    cp(src / "parameters.txt", d / "parameters.txt")
    put(d / "experiment.md", """
# Proteomics: condition A vs condition B, SCIEX TripleTOF 6600 DIA (MaxQuant / MaxDIA)

`proteinGroups.txt` is the MaxQuant protein table of six DIA runs (SWATH, 64 variable windows) on a SCIEX TripleTOF
6600, searched with MaxDIA in library mode (MaxQuant 1.6.17.0, match between runs off; settings in `parameters.txt`).
The sample is a mixed proteome digest (human, yeast and E. coli proteins) prepared in two conditions:
- condition A: runs 08, 10, 12;
- condition B: runs 09, 11, 13.
The runs are technical replicates (injections) of the two preparations. Use the LFQ intensities.

Question: which proteins differ in abundance between A and B, and how do the three species behave?

Report differential abundance (FDR 0.05) in `proteins_de.csv`, the median log2(A/B) per species, how much is missing,
and whether any hits depend on imputed values.
""")
    source_md(d, d.name, """
**Data.** MaxDIA benchmark (Sinitcyn P et al., "MaxDIA enables library-based and library-free data-independent
acquisition proteomics", Nat Biotechnol 2021;39:1563-1573, doi:10.1038/s41587-021-00968-7), PRIDE PXD022589,
`SCIEX-HYE-txt_library_mode.zip` (https://ftp.pride.ebi.ac.uk/pride/data/archive/2021/07/PXD022589/). The raw data
are LFQbench HYE124 (Navarro P et al., Nat Biotechnol 2016;34:1130-1136; PRIDE PXD002952); run-to-condition mapping
from the community SDRF of PXD002952.

**Licence.** CC0 (PRIDE).

**What was done.** Only `proteinGroups.txt` and `parameters.txt` were taken from MaxQuant's `txt` output (by HTTP range
requests); both unchanged.
""")
    put(ans / "EXPECTED.md", """
# 14-proteomics-hye: expected result

The design (LFQbench HYE124): A = 65% human, 30% yeast, 5% E. coli; B = 65% human, 15% yeast, 20% E. coli. Expected
log2(A/B): human 0 (every human protein is a true null), yeast +1, E. coli -2.

BenchAnalyst (PUBLIC-VALIDATION.md section 11; filter contaminants/decoys/only-by-site, >= 2 valid values in a group,
no normalization (MaxLFQ), limma-trend, no imputation): 3,930 groups kept, 3,352 tested; median log2(A/B) human +0.03,
yeast +1.04, E. coli -1.98. Called at FDR 0.05: yeast 67.9%, E. coli 79.4%, human 6.8% (1.2% with |log2FC| > 0.5): the
technical replicates make tiny human shifts "significant". With down-shift imputation 227 extra hits rest on imputed
values (9 of them human, i.e. false). Missingness is MNAR-like (Spearman ~ -0.45 between missing fraction and mean
intensity).
""")


# ------------------------------------------------------------------ 15. Seahorse
@folder("15-seahorse-wave", None, "5-10 (custom step)", "seahtrue 1.8.0 example: XFe96 Wave export, PBMC density titration",
        "Artistic-2.0 (package)", "no built-in tool: a custom step reading a real Wave export (Rate sheet)",
        "no published per-well values; OCR should rise with cell number (Wave's normalized rates in the workbook)",
        note="no Seahorse assay exists in detect.py; the Rate table's Well column reads as a long plate table, exactly "
             "as for the synthetic Seahorse demo folder (the workbook alone gives no assay)")
def build_seahorse(d, ans):
    import openpyxl
    pkg = fetch_package(SEAHTRUE, ["seahtrue/inst/extdata/20191219_SciRep_PBMCs_donor_A.xlsx", "seahtrue/DESCRIPTION"])
    x = pkg / "seahtrue/inst/extdata/20191219_SciRep_PBMCs_donor_A.xlsx"
    cp(x, d / x.name)
    wb = openpyxl.load_workbook(x, read_only=True, data_only=True)
    with open(d / "rate.csv", "w", newline="") as f:
        w = csv.writer(f)
        for row in wb["Rate"].iter_rows(values_only=True):
            if any(v is not None for v in row):
                w.writerow(["" if v is None else v for v in row])
    put(d / "experiment.md", """
# Seahorse XFe96: PBMC seeding density, OCR and ECAR (Wave export)

One XFe96 plate of human peripheral blood mononuclear cells (PBMCs) from one donor (donor A), run on 19 Dec 2019.
Seeding densities (cells per well, as in the Wave group layout): 50,000, 100,000, 150,000, 200,000, 250,000 and
300,000, in columns of 8 or 16 wells; background wells A01, A12, H01, H12 (no cells).
Injections (3 measurement cycles each): baseline; port A FCCP; port B antimycin A / rotenone (AM/ROT); port C
monensin with Hoechst (for counting the nuclei afterwards). Wave background-corrected the rates.

Files: `20191219_SciRep_PBMCs_donor_A.xlsx`, the Wave export (sheets Assay Configuration, Rate, Normalized Rate,
Raw, Calibration, Operation Log); `rate.csv`, its Rate sheet as CSV (OCR in pmol/min, ECAR in mpH/min, PER).

Question: how do basal and maximal (FCCP) oxygen consumption scale with the number of cells seeded, and which density
gives a usable signal?

Report per density: basal OCR (baseline minus the AM/ROT rate), maximal OCR (FCCP minus AM/ROT), spare capacity and
basal ECAR in `summary.csv`, and flag wells that did not respond to an injection.
""")
    source_md(d, d.name, """
**Data.** The example Wave export `inst/extdata/20191219_SciRep_PBMCs_donor_A.xlsx` of the Bioconductor package
seahtrue 1.8.0 (de Boer V, Smits G, Zhang X; doi:10.18129/B9.bioc.seahtrue). Assay name "20191219 SciRep PBMCs donor
A", project "Normalisation project PBMCs" (de Boer lab, Wageningen; by its name likely the data of Janssen JJE et al.,
"Novel standardized method for extracellular flux analysis of oxidative and glycolytic metabolism in peripheral blood
mononuclear cells", Sci Rep 2021;11:1662; not verified).

**Licence.** Artistic-2.0 (the package; no separate data licence stated).

**What was done.** The workbook unchanged; `rate.csv` is its 'Rate' sheet written as CSV, values unchanged (the
custom-step demo reads a Rate table as CSV). BenchAnalyst has no Seahorse tool and no Seahorse assay in its folder
detection: this folder tests a custom step on a real export.
""")
    put(ans / "EXPECTED.md", """
# 15-seahorse-wave: expected result

No published per-well values were compared. What should hold: basal and FCCP-stimulated OCR rise with the number of
cells seeded (roughly linearly at the lower densities), and the background wells stay near 0. Wave's own rates per
10,000 Hoechst-counted cells are in the workbook's 'Normalized Rate' sheet (cell counts per well in 'Assay
Configuration', Normalization Values), so normalized OCR should be roughly flat across densities where the assay is in
range. BenchAnalyst's folder detection is expected to report no assay (there is no Seahorse module); the analysis goes
through a custom step, as in the synthetic custom-step demo.
""")


# ------------------------------------------------------------------ verification (no model)
def verify_folder(d):
    from benchanalyst import start_sheet as ss
    from benchanalyst import web_preview as wp
    from benchanalyst.detect import detect_folder
    from benchanalyst.stages import raw_files
    det = detect_folder(d)
    sheet_text = (d / "experiment.md").read_text() if (d / "experiment.md").exists() else ""
    groups = ss.guess_groups(det, d, sheet_text)
    prev, errs = [], []
    for f in raw_files(d):
        p = d / f["name"]
        kind = wp.preview_kind(p, f)
        try:
            if kind in ("image", "movie", "stack", "channels", "gel"):
                info = wp.image_info(p)
                png = wp.image_png(p, wp.THUMB, "mean")
            elif kind == "fcs":
                info = wp.fcs_info(p)
                png = wp.fcs_png(p, info["x"], info["y"], 360) if info.get("x") and info.get("y") else b""
            elif kind == "cells":
                info, png = wp.cells_info(p), b""
            elif kind in ("plate", "matrix", "table"):
                info, png = wp.table_info(p, kind), b""
            elif kind in ("text", "pdf"):
                info, png = wp.text_info(p), b""
            else:
                info, png = {"type": "none"}, b""
            ok = bool(info) and info.get("type") != "none" or kind == "none"
            prev.append({"file": f["name"], "kind": kind, "ok": ok, "png_bytes": len(png or b""),
                         "detail": {k: info.get(k) for k in ("type", "shape", "axes", "events", "cells", "rows", "error")
                                    if info.get(k) is not None}})
        except Exception as e:  # noqa: BLE001 - reported, not fatal
            errs.append(f"{f['name']}: {type(e).__name__}: {str(e)[:160]}")
            prev.append({"file": f["name"], "kind": kind, "ok": False, "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return {"assay": det.get("assay"), "label": det.get("label"), "confidence": det.get("confidence"),
            "evidence": det.get("evidence"), "issues": det.get("issues"), "sheet": det.get("sheet"),
            "samples": (det.get("samples") or [])[:12], "n_samples": len(det.get("samples") or []),
            "groups": groups, "files_line": ss.files_line(det, groups),
            "suggestions": ss.suggestions(det, groups, sheet_text), "draft_sheet": det.get("draft_sheet"),
            "previews": prev, "preview_errors": errs}


def size_of(d):
    return sum(p.stat().st_size for p in Path(d).rglob("*") if p.is_file())


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def write_readme(out, results):
    rows = []
    for name, meta in FOLDERS.items():
        r = results.get(name)
        if r is None:
            continue
        want = meta["assay"]
        got = r["assay"]
        mark = "ok" if got == want else ("ok (none expected)" if want is None and got is None else "WRONG")
        det = f"{r['label']} ({r['confidence']}) {mark}" if got else f"none {mark}"
        if mark == "WRONG" and meta.get("note"):
            det = f"{r['label']} ({r['confidence']}): {meta['note']}"
        rows.append(f"| `{name}/` | {meta['tests']} | {meta['source']} | {human(size_of(out / name))} | "
                    f"{r.get('expected') or meta['expected']} | {meta['minutes']} | {det} |")
    table = ("| folder | what it tests | source | size | expected result (details in `demo-real-answers/`) | minutes | "
             "detected as |\n|---|---|---|---|---|---|---|\n" + "\n".join(rows))
    text = TEMPLATE.read_text().replace("{{TABLE}}", table).replace("{{BUILT}}", time.strftime("%Y-%m-%d %H:%M"))
    answers_root(out).mkdir(parents=True, exist_ok=True)
    (answers_root(out) / "README.md").write_text(text)   # with the expected values: outside the data folders


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--only", nargs="*", help="folder names to rebuild (default: all)")
    ap.add_argument("--verify-only", action="store_true")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    names = a.only or list(FOLDERS)
    results = {}
    vfile = answers_root(out) / "verification.json"
    if vfile.exists():
        results = json.loads(vfile.read_text())
    for name in names:
        meta = FOLDERS[name]
        d, ans = out / name, answers_root(out) / name
        if not a.verify_only:
            for x in (d, ans):
                if x.exists():
                    shutil.rmtree(x)
                x.mkdir(parents=True)
            t0 = time.time()
            extra = meta["build"](d, ans) or {}
            print(f"built {name} ({human(size_of(d))}, {time.time() - t0:.0f} s)", flush=True)
        r = verify_folder(d)
        if not a.verify_only:
            r["expected"] = extra.get("expected")
        elif results.get(name, {}).get("expected"):
            r["expected"] = results[name]["expected"]
        results[name] = r
        ok = r["assay"] == meta["assay"]
        bad_prev = [p for p in r["previews"] if not p["ok"]]
        print(f"  detect: {r['assay']} ({r['confidence']}) {'OK' if ok else 'expected ' + str(meta['assay'])}; "
              f"{r['files_line']}", flush=True)
        print(f"  groups: {(r['groups'] or {}).get('groups') and [g['name'] for g in r['groups']['groups']]} "
              f"from {(r['groups'] or {}).get('source')}; suggestions: {r['suggestions'][:2]}", flush=True)
        print(f"  previews: {len(r['previews']) - len(bad_prev)}/{len(r['previews'])} ok"
              + (f"; failed: {[p['file'] for p in bad_prev][:5]}" if bad_prev else ""), flush=True)
        if r["issues"]:
            print(f"  issues: {r['issues']}", flush=True)
    vfile.parent.mkdir(parents=True, exist_ok=True)
    vfile.write_text(json.dumps(results, indent=1, default=str))
    write_readme(out, results)
    print(f"README: {out / 'README.md'}")


if __name__ == "__main__":
    main()
