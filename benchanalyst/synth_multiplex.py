"""Synthetic multiplex immunoassay plates with known truth and planted problems.

One 96-well plate of 8 cytokines: 7 standards (4-fold from the top) and 2 blank wells in duplicate, 24 samples
(12 control, 12 LPS) and a QC control in duplicate. Each analyte's MFI follows a 5PL (or 4PL) curve over a background,
with multiplicative and additive noise and a Poisson bead count per well and region. Planted problems (any subset):

- "hook":       IL-1b's signal falls at the top standards (a high-dose hook): the top standard reads below the next;
- "low_beads":  IL-10's bead region is under-loaded (about 22 beads per well, below the usual 50);
- "swapped":    IFN-g's expected concentrations for Standard3 and Standard5 are swapped in the file;
- "high_blank": IL-8's blank wells read far above its lowest standards (contaminated buffer);
- "low_bead_well": one TNF-a well (S07, first replicate) has 31 beads.

Writers: xPONENT output CSV (default), Bio-Plex Manager export (.xlsx), MSD Discovery Workbench export (.txt), a long
table (.csv), and LEGENDplex FCS files (one per well, beads A/B on FSC/SSC, bead IDs on APC, reporter on PE).

    make_plate(out_dir, seed=0, fmt="xponent", plant=(...), dilution=2) -> truth (dict)
    make_legendplex(out_dir, seed=0, plant=(...)) -> truth
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

# name: bead region, top standard (pg/mL), 5PL (net MFI) d (top), c (inflection), b, g; sample medians control / LPS
ANALYTES = {
    "IL-6": dict(region=19, top=10000, d=24000, c=1800, b=1.05, g=1.0, ctrl=60.0, lps=1800.0),
    "TNF-a": dict(region=36, top=10000, d=18000, c=2500, b=1.0, g=0.85, ctrl=50.0, lps=600.0),
    "IL-10": dict(region=56, top=10000, d=15000, c=3000, b=1.1, g=1.0, ctrl=60.0, lps=500.0),
    "IL-1b": dict(region=39, top=10000, d=20000, c=1500, b=1.2, g=1.0, ctrl=40.0, lps=300.0),
    "IFN-g": dict(region=43, top=10000, d=21000, c=2200, b=1.0, g=1.0, ctrl=50.0, lps=250.0),
    "IL-8": dict(region=27, top=10000, d=26000, c=1200, b=1.1, g=1.2, ctrl=80.0, lps=900.0),
    "IL-2": dict(region=38, top=10000, d=16000, c=2600, b=1.0, g=1.0, ctrl=40.0, lps=70.0),
    "IL-17A": dict(region=76, top=10000, d=14000, c=3500, b=1.0, g=1.0, ctrl=3.0, lps=5.0),
}
LEVELS = [f"Standard{i}" for i in range(1, 8)]          # Standard1 = top
FACTOR = 4.0
BACKGROUND = 15.0
PLANTS = ("hook", "low_beads", "swapped", "high_blank", "low_bead_well")
GROUPS = ("control", "LPS")
BEAD_IDS = {"IL-6": "A4", "TNF-a": "A5", "IL-10": "A6", "IL-1b": "A7", "IFN-g": "B2", "IL-8": "B3", "IL-2": "B4",
            "IL-17A": "B5"}

SHEET = """# Cytokine multiplex, LPS vs control serum (plate {plate})

Luminex bead-based multiplex (xMAP), {n} serum samples in duplicate at a 1:{dil:g} dilution, 7-point standard curve
(4-fold from 10,000 pg/mL; Standard1 is the top) and two background wells, analyzed on {instrument}.

Analytes: {analytes}

Groups: S01 to S12 control; S13 to S24 LPS. One mouse per sample (biological replicates).

Report each sample's concentration of every analyte in `cytokines.csv` (one row per sample and analyte, with the
status: in range, <LLOQ or >ULOQ), and compare LPS with control for each analyte.
"""


def curve(x, p):
    x = np.clip(np.asarray(x, float), 0, None)
    return p["d"] * (1 - 1 / np.power(1 + np.power(x / p["c"], p["b"]), p["g"]))


def _hook(x):
    return 1.0 / (1.0 + (np.asarray(x, float) / 7000.0) ** 2)


def standards(analyte_top=10000.0):
    return {lv: analyte_top / FACTOR ** i for i, lv in enumerate(LEVELS)}


def design(seed=0, n_samples=24, dilution=2.0, plant=PLANTS):
    """The wells: [(well, sample, kind, {analyte: (expected conc in the well or nan)})], and the truth per sample."""
    rng = np.random.default_rng(seed)
    wells = [f"{r}{c}" for c in range(1, 13) for r in "ABCDEFGH"]          # column-wise, as plates are filled
    layout, k = [], 0

    def put(label, kind, n=2):
        nonlocal k
        for _ in range(n):
            layout.append((wells[k], label, kind))
            k += 1
    put("Background0", "blank")
    for lv in LEVELS:
        put(lv, "standard")
    put("Control1", "control")
    samples = [f"S{i:02d}" for i in range(1, n_samples + 1)]
    for s in samples:
        put(s, "sample")
    truth = {}
    for i, s in enumerate(samples):
        grp = GROUPS[0] if i < n_samples // 2 else GROUPS[1]
        truth[s] = {"group": grp, "conc": {}}
        for a, p in ANALYTES.items():
            med = p["ctrl"] if grp == "control" else p["lps"]
            truth[s]["conc"][a] = float(med * np.exp(rng.normal(0, 0.45)))    # in the sample (before dilution)
    control_conc = {a: 300.0 for a in ANALYTES}
    return layout, truth, control_conc


def simulate(seed=0, n_samples=24, dilution=2.0, plant=PLANTS):
    """One row per well and analyte: well, sample, kind, analyte, mfi, count, expected (file), dilution."""
    rng = np.random.default_rng(seed + 1000)
    layout, truth, ctrl = design(seed, n_samples, dilution, plant)
    rows = []
    for well, label, kind in layout:
        for a, p in ANALYTES.items():
            stds = standards(p["top"])
            if kind == "standard":
                x = stds[label]
            elif kind == "blank":
                x = 0.0
            elif kind == "control":
                x = ctrl[a] / dilution
            else:
                x = truth[label]["conc"][a] / dilution
            net = curve(x, p)
            if a == "IL-1b" and "hook" in plant:
                net = net * _hook(x)
            lam = 22 if (a == "IL-10" and "low_beads" in plant) else 95
            count = int(rng.poisson(lam))
            if "low_bead_well" in plant and a == "TNF-a" and label == "S07" and not any(
                    r["sample"] == "S07" and r["analyte"] == "TNF-a" for r in rows):
                count = 31
            # the median of fewer beads is noisier: the multiplicative noise grows as 1/sqrt(beads)
            sd = 0.05 * np.sqrt(95.0 / max(count, 1))
            mfi = (BACKGROUND + net) * np.exp(rng.normal(0, sd)) + rng.normal(0, 3)
            if a == "IL-8" and "high_blank" in plant and kind == "blank":
                mfi = 420.0 * np.exp(rng.normal(0, 0.05))
            exp = stds[label] if kind == "standard" else float("nan")
            if kind == "standard" and a == "IFN-g" and "swapped" in plant and label in ("Standard3", "Standard5"):
                exp = stds["Standard5" if label == "Standard3" else "Standard3"]
            rows.append({"well": well, "sample": label, "kind": kind, "analyte": a, "mfi": round(float(max(mfi, 1.0)), 1),
                         "count": count, "expected": exp, "dilution": dilution if kind in ("sample", "control") else 1.0})
    return pd.DataFrame(rows), truth


def _truth(df, truth, dilution, plant, fmt):
    return {"analytes": list(ANALYTES), "samples": truth, "dilution": dilution, "plant": list(plant), "format": fmt,
            "standards": {a: standards(p["top"]) for a, p in ANALYTES.items()}, "groups": list(GROUPS),
            "expect": {"hook": "IL-1b" if "hook" in plant else None, "low_beads": "IL-10" if "low_beads" in plant else None,
                       "swapped": "IFN-g" if "swapped" in plant else None,
                       "high_blank": "IL-8" if "high_blank" in plant else None}}


# ------------------------------------------------------------------ writers
def _q(v):
    return f'"{v}"'


def write_xponent(path, df, plate="Plate1", units="pg/mL"):
    an = list(dict.fromkeys(df["analyte"]))
    wells = list(dict.fromkeys(df["well"]))
    by = {(w, a): r for w, a, r in zip(df["well"], df["analyte"], df.to_dict("records"))}
    lines = [",".join([_q("Program"), _q("xPONENT"), "", _q("MAGPIX")]), ",".join([_q("Build"), _q("4.3.229.0")]),
             ",".join([_q("Date"), _q("11/30/2026"), _q("10:12 AM")]), "",
             ",".join([_q("SN"), _q("MAGPX00000000")]), ",".join([_q("Batch"), _q(plate)]),
             ",".join([_q("ProtocolName"), _q("Mouse cytokine 8-plex")]), "",
             ",".join([_q("Samples"), _q(str(len(set(df["sample"])))), "", _q("Min Events"), _q("50"), _q("Per Bead")]),
             "", _q("Results"), ""]
    loc = {w: f"{i + 1}(1,{w})" for i, w in enumerate(wells)}

    def block(name, field, fmt="{:.1f}", extra_total=False):
        out = [",".join([_q("DataType:"), _q(name)]),
               ",".join([_q("Location"), _q("Sample")] + [_q(a) for a in an] + ([_q("Total Events")] if extra_total else []))]
        for w in wells:
            r0 = by[(w, an[0])]
            vals = [fmt.format(by[(w, a)][field]) for a in an]
            tot = [str(sum(int(by[(w, a)]["count"]) for a in an) + 40)] if extra_total else []
            out.append(",".join([_q(loc[w]), _q(r0["sample"])] + [_q(v) for v in vals + tot]))
        return out + [""]
    lines += block("Median", "mfi", extra_total=True)
    bg = {a: float(np.mean([by[(w, a)]["mfi"] for w in wells if by[(w, a)]["kind"] == "blank"])) for a in an}
    net = df.assign(net=[m - bg[a] for m, a in zip(df["mfi"], df["analyte"])])
    by_net = {(w, a): r for w, a, r in zip(net["well"], net["analyte"], net.to_dict("records"))}
    lines += [",".join([_q("DataType:"), _q("Net MFI")]), ",".join([_q("Location"), _q("Sample")] + [_q(a) for a in an])]
    for w in wells:
        lines.append(",".join([_q(loc[w]), _q(by[(w, an[0])]["sample"])] + [_q(f"{by_net[(w, a)]['net']:.1f}") for a in an]))
    lines.append("")
    lines += block("Count", "count", fmt="{:d}")
    lines += [",".join([_q("DataType:"), _q("Units")]), ",".join([_q("Analyte:")] + [_q(a) for a in an]),
              ",".join([_q("BeadID:")] + [_q(str(ANALYTES[a]["region"])) for a in an]),
              ",".join([_q("Units:")] + [_q(units) for _ in an]), ""]
    lines += [",".join([_q("DataType:"), _q("Standard Expected Concentration")]),
              ",".join([_q("Analyte:")] + [_q(a) for a in an])]
    for lv in LEVELS:
        w = next(w for w in wells if by[(w, an[0])]["sample"] == lv)
        lines.append(",".join([_q(lv)] + [_q(f"{by[(w, a)]['expected']:g}") for a in an]))
    lines.append("")
    lines += [",".join([_q("DataType:"), _q("Dilution Factor")]),
              ",".join([_q("Location"), _q("Sample"), _q("Dilution Factor")])]
    for w in wells:
        r0 = by[(w, an[0])]
        lines.append(",".join([_q(loc[w]), _q(r0["sample"]), _q(f"{r0['dilution']:g}")]))
    lines += ["", ",".join([_q("DataType:"), _q("Audit Logs")]), ",".join([_q("UserName"), _q("Date"), _q("Message")]), ""]
    Path(path).write_text("\n".join(lines) + "\n")


def write_bioplex(path, df):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Bio-Plex Manager 6.2 export"])
    ws.append([])
    an = list(dict.fromkeys(df["analyte"]))
    hdr = ["Type", "Well", "Outlier State", "Description", "FI", "FI - Bkgd", "Std Dev", "%CV", "Obs Conc", "Exp Conc",
           "(Obs/Exp) * 100", "Dilution", "Bead Count"]
    sidx = {}
    for a in an:
        d = df[df.analyte == a]
        bg = float(d[d.kind == "blank"]["mfi"].mean())
        ws.append(["Analyte:", f"{a} ({ANALYTES[a]['region']})"])
        ws.append(hdr)
        for _, r in d.iterrows():
            if r["kind"] == "blank":
                t = "B"
            elif r["kind"] == "standard":
                t = f"S{LEVELS.index(r['sample']) + 1}"
            elif r["kind"] == "control":
                t = "C1"
            else:
                sidx.setdefault(r["sample"], len(sidx) + 1)
                t = f"X{sidx[r['sample']]}"
            ws.append([t, r["well"], "", r["sample"] if r["kind"] == "sample" else "", r["mfi"], round(r["mfi"] - bg, 1),
                       "", "", "", (r["expected"] if r["kind"] == "standard" else None), "",
                       r["dilution"] if r["kind"] in ("sample", "control") else None, int(r["count"])])
        ws.append([])
    wb.save(path)


def write_msd(path, df, plate="Plate_1"):
    hdr = ["Plate Name", "Sample", "Assay", "Well", "Spot", "Dilution", "Concentration", "Signal", "Adjusted Signal",
           "Mean", "Adj. Sig. Mean", "CV", "Calc. Concentration"]
    lines = ["\t".join(hdr)]
    spot = {a: i + 1 for i, a in enumerate(dict.fromkeys(df["analyte"]))}
    for _, r in df.iterrows():
        smp = {"Background0": "Blank"}.get(r["sample"], r["sample"].replace("Standard", "Calibrator"))
        conc = f"{r['expected']:g}" if r["kind"] == "standard" else ""
        w = f"{r['well'][0]}{int(r['well'][1:]):02d}"
        lines.append("\t".join([plate, smp, r["analyte"], w, str(spot[r["analyte"]]),
                                f"{r['dilution']:g}", conc, f"{r['mfi'] * 40:.0f}", "", "", "", "", ""]))
    Path(path).write_text("\n".join(lines) + "\n")


def write_long(path, df, plate="plate1"):
    out = df.assign(plate=plate)[["plate", "well", "sample", "kind", "analyte", "mfi", "count", "expected", "dilution"]]
    out = out.rename(columns={"kind": "type", "count": "bead count", "mfi": "MFI"})
    out.to_csv(path, index=False)


def make_plate(out_dir, seed=0, fmt="xponent", plant=PLANTS, dilution=2.0, n_samples=24, plate="Plate1",
               sheet=True):
    """Write one synthetic plate in the given format, the experiment sheet and truth.json. Returns the truth."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    df, truth = simulate(seed, n_samples, dilution, plant)
    name = {"xponent": f"{plate}_xponent.csv", "bioplex": f"{plate}_bioplex.xlsx", "msd": f"{plate}_msd.txt",
            "long": f"{plate}_long.csv"}[fmt]
    {"xponent": write_xponent, "bioplex": write_bioplex, "msd": write_msd, "long": write_long}[fmt](out / name, df)
    if sheet:
        inst = {"xponent": "a Luminex MAGPIX (xPONENT)", "bioplex": "a Bio-Plex 200 (Bio-Plex Manager)",
                "msd": "an MSD QuickPlex (Discovery Workbench)", "long": "a Luminex 200"}[fmt]
        (out / "experiment.md").write_text(SHEET.format(plate=plate, n=n_samples, dil=dilution, instrument=inst,
                                                        analytes=", ".join(ANALYTES)))
    t = _truth(df, truth, dilution, plant, fmt)
    t["file"] = name
    (out / ".truth.json").write_text(json.dumps(t, indent=1))
    return t


# ------------------------------------------------------------------ LEGENDplex (FCS, one file per well)
LP_LEVELS = [f"C{i}" for i in range(7, -1, -1)]           # C7 = top ... C1, C0 = zero


def _write_fcs(path, x, names, stains):
    import flowio
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=names,
                          opt_channel_names=stains, metadata_dict={"$CYT": "synthetic LEGENDplex"})


def make_legendplex(out_dir, seed=0, plant=("low_beads",), n_samples=12, dilution=2.0, beads=300, sheet=True):
    """LEGENDplex FCS files: C7..C0 standards and samples in duplicate (files <label>_<rep>.fcs), a layout file
    (file -> sample), the panel in the sheet. Returns the truth (with the per-file reporter medians)."""
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    analytes = list(BEAD_IDS)
    groups = {"A": [a for a in analytes if BEAD_IDS[a].startswith("A")],
              "B": [a for a in analytes if BEAD_IDS[a].startswith("B")]}
    size = {"A": (45000.0, 25000.0), "B": (80000.0, 60000.0)}
    top = 10000.0
    stds = {lv: (top / FACTOR ** i if lv != "C0" else 0.0) for i, lv in enumerate(LP_LEVELS)}
    samples = [f"S{i:02d}" for i in range(1, n_samples + 1)]
    truth = {"samples": {}, "standards": {lv: v for lv, v in stds.items()}, "medians": {}, "panel": {BEAD_IDS[a]: a for a in analytes}}
    for i, s in enumerate(samples):
        grp = GROUPS[0] if i < n_samples // 2 else GROUPS[1]
        truth["samples"][s] = {"group": grp, "conc": {a: float((ANALYTES[a]["ctrl"] if grp == "control" else
                                                                ANALYTES[a]["lps"]) * np.exp(rng.normal(0, 0.4)))
                                                     for a in analytes}}
    layout = []
    names, stains = ["FSC-A", "SSC-A", "PE-A", "APC-A"], ["", "", "PE", "APC"]
    files = [(lv, rep) for lv in LP_LEVELS for rep in (1, 2)] + [(s, rep) for s in samples for rep in (1, 2)]
    for label, rep in files:
        f = f"{label}_{rep}"
        layout.append((f"{f}.fcs", label))
        ev = []
        for g, ans in groups.items():
            for k, a in enumerate(ans):
                x = stds[label] if label in stds else truth["samples"][label]["conc"][a] / dilution
                med = BACKGROUND * 3 + curve(x, ANALYTES[a])
                n = int(rng.poisson(28 if (a == "IL-10" and "low_beads" in plant) else beads))
                fsc = size[g][0] * np.exp(rng.normal(0, 0.05, n))
                ssc = size[g][1] * np.exp(rng.normal(0, 0.06, n))
                apc = 10 ** (2.6 + 0.55 * k + rng.normal(0, 0.05, n))
                pe = med * np.exp(rng.normal(0, 0.25, n))
                ev.append(np.column_stack([fsc, ssc, pe, apc]))
                truth["medians"].setdefault(f, {})[a] = float(med)
        nd = int(0.08 * sum(len(e) for e in ev))
        debris = np.column_stack([rng.uniform(2000, 20000, nd), rng.uniform(1000, 15000, nd),
                                  rng.lognormal(3, 1, nd), rng.lognormal(4, 1.2, nd)])
        x = np.vstack(ev + [debris])
        x = x[rng.permutation(len(x))]
        _write_fcs(out / f"{f}.fcs", np.clip(x, 0, 262143), names, stains)
    pd.DataFrame(layout, columns=["file", "sample"]).to_csv(out / "layout.csv", index=False)
    if sheet:
        panel = "; ".join(f"{BEAD_IDS[a]} {a}" for a in analytes)
        (out / "experiment.md").write_text(
            f"# LEGENDplex mouse inflammation panel, LPS vs control\n\nLEGENDplex bead-based immunoassay read on a flow "
            f"cytometer: one FCS file per well (layout.csv maps files to samples). Standards C7 (top, {top:g} pg/mL) to "
            f"C1 in 4-fold steps, C0 is the zero standard. Serum at 1:{dilution:g}.\n\nPanel (bead ID: analyte): "
            f"{panel}.\n\nSamples S01-S{n_samples // 2:02d} are control mice, the rest received LPS.\n\nReport each "
            "sample's concentrations in `cytokines.csv`.\n")
    truth["dilution"] = dilution
    truth["plant"] = list(plant)
    (out / ".truth.json").write_text(json.dumps(truth, indent=1))
    return truth
