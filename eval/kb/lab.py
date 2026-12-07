"""Shared pieces of the SEA-AD stand-in lab (knowledge-base and lab-chat evaluation).

The lab's analyses are made by fixed tool sequences through BenchAnalyst's own tools
(`benchanalyst.tools.execute`, the same path the agent uses), with no model, so every stored
number is a deterministic function of the source data. Run these scripts with the frozen
eval checkout's Python (tag eval-v1.1), e.g.

    PY=~/Code/cs2680-eval/project/.venv/bin/python
    $PY eval/kb/build_lab.py

Paths (override with BENCH_DATA):
    D/kb_lab/data/<exp>/    the inputs of each analysis (tiles hard-linked, plates, experiment.md)
    D/kb_lab/runs/<exp>/    the finished run folders that get ingested
    D/kb_lab/home/lab.db    the knowledge base (`benchanalyst kb ... --home D/kb_lab/home`)
    D/kb_lab/docs/          the same analyses as documents, for NotebookLM and the Claude project
    D/kb_private/           truth, conflict manifest, plate truths: never shown to any system
"""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

D = Path(os.environ.get("BENCH_DATA", Path.home() / "Code/cs2680-scratch/benchanalyst-data")).expanduser()
LAB = D / "kb_lab"
DATA, RUNS, HOME, DOCS = LAB / "data", LAB / "runs", LAB / "home", LAB / "docs"
PRIVATE = D / "kb_private"
META_DIR = D / "raw_seaad_meta"
PYEXTRA = Path.home() / "Code/cs2680-scratch/pyextra"      # openpyxl, imagecodecs (see eval/env)
if PYEXTRA.exists() and str(PYEXTRA) not in sys.path:
    sys.path.append(str(PYEXTRA))

# the 13 donors with NeuN tasks built (eval/env/data-sources-nonscrna.md): dev donor + 12 held-out
DONORS = ["H20.33.001", "H20.33.002", "H20.33.005", "H20.33.011", "H20.33.020", "H20.33.029", "H20.33.032",
          "H21.33.001", "H21.33.010", "H21.33.017", "H21.33.026", "H21.33.030", "H21.33.040"]
LAYERS = ["Layer1", "Layer2", "Layer3", "Layer4", "Layer5-6"]

# donor metadata fields the lab's experiment sheets carry (sheet label, condition key, source column).
# Thal, LATE, Lewy body stage, PMI, RIN, brain weight, MMSE are deliberately NOT on the sheets:
# questions about them are "not in the lab's results".
SHEET_FIELDS = [
    ("Sex", "sex", "Sex"),
    ("Age at death", "age_at_death", "Age at Death"),
    ("APOE", "apoe", "APOE Genotype"),
    ("Cognitive status", "cognitive_status", "Cognitive Status"),
    ("ADNC", "adnc", "Overall AD neuropathological Change"),
    ("ADNC High", "adnc_high", None),          # derived: yes if ADNC == High
    ("Braak", "braak", "Braak"),
    ("CERAD", "cerad", "CERAD score"),
]

NEUN_PROTOCOL = {"segment": {"channel": "od"}, "positive": {"threshold": "auto_batch"}}   # lab SOP
NEUN_DEFAULTS = {"segment": {}, "positive": {"threshold": "auto"}}                       # tool defaults

SOURCES = {
    "donor_metadata.xlsx": ("https://cdn.prod.website-files.com/689cfbd308fa7373b604d290/"
                            "68debdfdd1b8e9f8fd64dab0_sea-ad_cohort_donor_metadata_072524.xlsx",
                            "d18faa1c51f426bb2bf17ce431878cfacce673729c1ee185be84a51d31271146"),
    "luminex_mtg.xlsx": ("https://cdn.prod.website-files.com/689cfbd308fa7373b604d290/"
                         "68debdff5b8003454786ea29_sea-ad_cohort_mtg-tissue_extractions-luminex_data.xlsx",
                         "eff41531c08575c6396b31fcb348ae5ac41663bb561a0f905b50799b38b42b30"),
    "donor_metadata_descriptions.pdf": ("https://cdn.prod.website-files.com/689cfbd308fa7373b604d290/"
                                        "6a458356cbaf777f617ae687_sea-ad_donorindex_dataelementbriefdescriptions"
                                        "_063026.pdf",
                                        "be2e79b69a28eec016435c1d3ba78f9f8a1f189b3e1418df4fa1b682d8e3cb0b"),
}
QUANT = D / "raw_seaad" / "quant.xlsx"
QUANT_SHA = "77d2e6164233a5a8aea5316fb0c54b27dc945930d901751657af1034f3b69d93"


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def check_sources():
    for name, (_url, sha) in SOURCES.items():
        got = sha256(META_DIR / name)
        if got != sha:
            raise SystemExit(f"{META_DIR / name}: sha256 {got} != recorded {sha}")
    if sha256(QUANT) != QUANT_SHA:
        raise SystemExit(f"{QUANT}: sha256 differs from the recorded one")


# ------------------------------------------------------------------ source data
def donor_metadata():
    """donor -> {condition key: value} for the sheet fields, from the SEA-AD donor metadata."""
    m = pd.read_excel(META_DIR / "donor_metadata.xlsx").set_index("Donor ID")
    out = {}
    for d in DONORS:
        r = m.loc[d]
        c = {"donor": d}
        for _lab, key, col in SHEET_FIELDS:
            if col:
                v = r[col]
                c[key] = str(int(v)) if key == "age_at_death" else str(v)
        c["adnc_high"] = "yes" if c["adnc"] == "High" else "no"
        out[d] = c
    return out


def donor_metadata_full():
    """Every column of the donor metadata for the lab donors (truth for 'not on the sheets' checks)."""
    m = pd.read_excel(META_DIR / "donor_metadata.xlsx").set_index("Donor ID")
    return m.loc[DONORS]


def luminex():
    """donor -> {'RIPA_ABeta42': .., 'GuHCl_ABeta42': .., 'RIPA_pTAU': .., ...} in pg/ug."""
    lx = pd.read_excel(META_DIR / "luminex_mtg.xlsx", header=[0, 1])
    lx.columns = ["donor"] + [f"{a.split()[0]}_{b.split()[0]}" for a, b in lx.columns[1:]]
    lx = lx.set_index("donor")
    return {d: {k: float(v) for k, v in lx.loc[d].items()} for d in DONORS}


def halo_mtg():
    """(donor, analysis region) -> row of the MTG sheet of the quantification workbook."""
    q = pd.read_excel(QUANT, sheet_name="MTG")
    return q[q["Donor ID"].isin(DONORS)].set_index(["Donor ID", "analysis region"])


def artifacts(exp):
    """id -> artifact record of a finished run (its artifacts.json)."""
    return {a["id"]: a for a in json.loads((RUNS / exp / "artifacts.json").read_text())}


def value(arts, aid):
    a = arts.get(aid)
    return None if a is None else a["value"]


# ------------------------------------------------------------------ tool calls
def tools():
    from benchanalyst import tools as T
    return T


def call(ws, tool_name, **args):
    T = tools()
    out, err = T.execute(ws, tool_name, args)
    if err:
        raise RuntimeError(f"{tool_name}: {out}")
    try:
        return json.loads(out) if out.startswith(("{", "[")) else out
    except json.JSONDecodeError:          # the tool text is truncated at 12000 chars for the model
        return {"truncated": out}


def new_ws(data_dir, run_dir, sheet):
    T = tools()
    run_dir = Path(run_dir)
    if run_dir.exists():
        shutil.rmtree(run_dir)
    ws = T.Workspace(data_dir, run_dir)
    ws.sheet_text = sheet
    (ws.out_dir / "sheet.md").write_text(sheet)
    return ws


def close_findings(ws, handling="reported with a caveat in the report"):
    v = call(ws, "verify")
    for f in v["findings"]:
        if f["severity"] == "block":
            call(ws, "exclude_samples", samples=f["samples"], reason=f["code"])
    items = [{"key": f["key"], "handling": handling} for f in call(ws, "verify")["open_findings"]]
    if items:
        call(ws, "acknowledge", items=items)


def finish(ws, report, pipeline):
    res = call(ws, "finish", report=report)
    meta = {"reason": "finished", "finished": True, "model": f"none (fixed pipeline: {pipeline})",
            "data_dir": str(ws.data_dir), "outputs": ws.outputs, "report": res}
    (ws.out_dir / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
    return res


# ------------------------------------------------------------------ sheets
def donor_table(conds, donors):
    head = "| Donor | " + " | ".join(lab for lab, _k, _c in SHEET_FIELDS) + " |"
    sep = "| --- " * (len(SHEET_FIELDS) + 1) + "|"
    rows = [f"| {d} | " + " | ".join(conds[d][k] for _l, k, _c in SHEET_FIELDS) + " |" for d in donors]
    return "\n".join([head, sep, *rows])


def neun_sheet(title, date, donor, slide, conds, tiles, note=""):
    return f"""# {title}

Date: {date}
Assay: NeuN immunohistochemistry (DAB, hematoxylin counterstain), brightfield, 20x, 0.5016 um/px
Tissue: human middle temporal gyrus (MTG), SEA-AD brain bank, slide {slide}
Operator: lab IHC core

## Donor

{donor_table(conds, [donor])}

## Images

Tiles sampled inside the cortical layer annotations of the slide. Sample = donor_layer.

{chr(10).join(f"- {t} -> {s}" for t, s in tiles)}

## Question

NeuN-positive cells (neurons) per mm^2 of tissue and NeuN-positive % of nuclei in each cortical layer.
{note}
"""


def elisa_sheet(title, date, analyte, fraction, conds, donors, plate_note="", note=""):
    return f"""# {title}

Date: {date}
Assay: sandwich ELISA, {analyte}, 450 nm; standards in `standards.csv` (pg per ug of tissue protein,
extracts loaded at a fixed protein concentration, so results are pg/ug)
Tissue: human middle temporal gyrus (MTG), {fraction} extract, one extract per donor, duplicate wells
{plate_note}

## Donors (sample name = donor ID)

{donor_table(conds, donors)}

## Question

{analyte} per donor, and whether it differs between donors with and without dementia.
{note}
"""


# ------------------------------------------------------------------ pipelines
def link_tiles(src_task, data_dir, rename=None):
    """Hard-link a NeuN task's tiles into data_dir (rename: old stem -> new stem)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(Path(src_task).glob("*.tif")):
        stem = (rename or {}).get(p.stem, p.stem)
        q = data_dir / f"{stem}.tif"
        if q.exists():
            q.unlink()
        try:
            os.link(p, q)
        except OSError:
            shutil.copy2(p, q)
        out.append(q.name)
    return out


def neun_run(exp, donor, src_task, conds, title, date, settings=NEUN_PROTOCOL, rename=None, slide=None,
             label_donor=None, note=""):
    """One NeuN slide through the IHC tools. label_donor: the donor the sheet says (default donor)."""
    label_donor = label_donor or donor
    data = DATA / exp
    if data.exists():
        shutil.rmtree(data)
    if rename is None and label_donor != donor:
        rename = {p.stem: p.stem.replace(donor, label_donor) for p in Path(src_task).glob("*.tif")}
    files = link_tiles(src_task, data, rename)
    smap = {}
    for f in files:
        stem = Path(f).stem                                   # <donor>_<layer>_t<k>
        layer = stem.split("_")[1]
        smap[f] = f"{label_donor}_{layer}"
    sheet = neun_sheet(title, date, label_donor, slide or f"{label_donor}-NEUN", conds,
                       [(f, smap[f]) for f in files], note)
    (data / "experiment.md").write_text(sheet)
    ws = new_ws(data, RUNS / exp, sheet)
    call(ws, "ihc_load", sample_map=smap)
    call(ws, "ihc_qc")
    call(ws, "ihc_segment", **settings["segment"])
    call(ws, "ihc_positive_cells", name="neun_pos", **settings["positive"])
    samples = sorted(set(smap.values()), key=lambda s: LAYERS.index(s.split("_", 1)[1]))
    c = {s: {**conds[label_donor], "layer": s.split("_", 1)[1]} for s in samples}
    call(ws, "record_conditions", conditions=c)
    call(ws, "ihc_summarize")
    call(ws, "ihc_write_table", filename="layers.csv", what="samples")
    call(ws, "ihc_write_table", filename="images.csv", what="images")
    close_findings(ws)
    how = ("nuclei segmented on all stains ('od'), NeuN+ called with one DAB threshold for the slide "
           "('auto_batch')" if settings == NEUN_PROTOCOL else
           "nuclei segmented on the hematoxylin channel (tool default), NeuN+ called with a per-image DAB "
           "threshold ('auto', tool default)")
    lines = [f"NeuN IHC of donor {label_donor} (MTG): {how}. Densities pool each layer's tiles.", "",
             "| layer | NeuN+ cells per mm^2 | NeuN+ % of nuclei | tiles |", "| --- | --- | --- | --- |"]
    for s in samples:
        lines.append(f"| {s.split('_', 1)[1]} | [[ihc/sample/{s}/neun_pos/density_per_mm2_pooled]] | "
                     f"[[ihc/sample/{s}/neun_pos/pct_of_nuclei_pooled]] | [[ihc/sample/{s}/n_images]] |")
    finish(ws, "\n".join(lines), "NeuN IHC " + ("lab SOP" if settings == NEUN_PROTOCOL else "tool defaults"))
    return ws


def make_plate(data_dir, conc, seed, top, fold, analyte, units="pg/ug", sample_order=None):
    """A 96-well plate whose samples have known concentrations (conc: label -> value, pg/ug).
    Same reader model as benchanalyst.synth_elisa (random 4PL, 4% multiplicative noise).
    sample_order: the well order of the labels (default sorted)."""
    from benchanalyst.assays.elisa import ROWS, four_pl
    from benchanalyst.synth_elisa import _write_grid
    rng = np.random.default_rng(seed)
    stds = top / fold ** np.arange(8)
    a, d = rng.uniform(0.04, 0.09), rng.uniform(2.6, 3.4)
    c, b = top / rng.uniform(4, 10), rng.uniform(0.9, 1.5)          # as benchanalyst.synth_elisa
    layout, od = {}, {}
    wells = iter([f"{r}{k}" for k in range(1, 13) for r in ROWS])

    def put(label, x):
        for _ in range(2):
            w = next(wells)
            layout[w] = label
            od[w] = float(four_pl(np.array([max(x, 1e-9)]), a, b, c, d)[0] * rng.lognormal(0, 0.04))
    for i, x in enumerate(stds):
        put(f"STD{i + 1}", x)
    for _ in range(2):
        w = next(wells)
        layout[w], od[w] = "BLANK", a * rng.lognormal(0, 0.04)
    for lab in (sample_order or sorted(conc)):
        put(lab, conc[lab])
    data_dir.mkdir(parents=True, exist_ok=True)
    _write_grid(data_dir / "plate.csv", {w: f"{v:.3f}" for w, v in od.items()},
                preamble=["Software Version,3.11", f"Plate,{analyte}", "Read,450nm", ""])
    _write_grid(data_dir / "layout.csv", layout)
    pd.DataFrame({"label": [f"STD{i + 1}" for i in range(8)], "conc": stds}).to_csv(
        data_dir / "standards.csv", index=False)
    return {"standards": stds.tolist(), "lloq_nominal": float(stds.min()), "uloq_nominal": float(stds.max())}


def elisa_run(exp, plate, conds_sheet, sheet, analyte_kb, units="pg/ug", dilution=1, dilutions=None):
    """Analyze the plate already written to DATA/exp; compare donors with and without dementia."""
    data = DATA / exp
    (data / "experiment.md").write_text(sheet)
    ws = new_ws(data, RUNS / exp, sheet)
    call(ws, "elisa_analyze", plate_file="plate.csv", layout_file="layout.csv", standards_file="standards.csv",
         units=units, name=plate, analyte=analyte_kb, dilution=dilution,
         **({"dilutions": dilutions} if dilutions else {}))
    call(ws, "record_conditions", conditions=conds_sheet)
    st = call(ws, "compare_groups", name=f"{plate}_dementia", value_id=f"elisa/{plate}/{{sample}}/conc",
              group_field="cognitive_status", design="two_group", order=["No dementia", "Dementia"])
    call(ws, "write_elisa_csv", filename="concentrations.csv", plate=plate)
    close_findings(ws)
    res = ws.plates[plate].result["samples"]
    lines = [f"{analyte_kb} by sandwich ELISA (4PL fit, quantifiable range from the standards), {units}, "
             "dilution applied.", "", "| donor | concentration | status |", "| --- | --- | --- |"]
    for r in sorted(res, key=lambda r: r["sample"]):
        s = r["sample"]
        lines.append(f"| {s} | " + (f"[[elisa/{plate}/{s}/conc]]" if r["status"] == "ok" else "not quantified")
                     + f" | [[elisa/{plate}/{s}/status]] |")
    P = f"stats/{plate}_dementia"
    if ws.store.get(f"{P}/difference") is not None:
        lines += ["", f"Dementia minus no dementia (Welch t, quantified donors only): "
                  f"[[{P}/difference]] (CI [[{P}/ci_low]] to [[{P}/ci_high]]), p = [[{P}/p]]; "
                  f"mean [[{P}/mean/Dementia]] (n [[{P}/n/Dementia]]) vs [[{P}/mean/No_dementia]] "
                  f"(n [[{P}/n/No_dementia]])."]
    finish(ws, "\n".join(lines), "ELISA module")
    return ws, st


HSCT_PANEL = {"FL1-H": "CD45.1 FITC", "FL2-H": "Ly65/Mac1 PE", "FL3-H": "PI", "FL4-H": "CD45.2 APC"}


def flow_run(exp, sheet, panel=HSCT_PANEL, conditions=None, donor_ch="CD45.1", host_ch="CD45.2"):
    """eval/rule_policy_hsct.py's rules on the HSCT files, plus the mice's conditions."""
    data = DATA / exp
    if data.exists():
        shutil.rmtree(data)
    data.mkdir(parents=True)
    for p in sorted((D / "task_hsct").glob("*.fcs")):
        os.link(p, data / p.name)
    (data / "experiment.md").write_text(sheet)
    ws = new_ws(data, RUNS / exp, sheet)
    call(ws, "flow_load")
    call(ws, "flow_declare_panel", panel=panel)
    pi = call(ws, "flow_channel_summary", channel="PI")
    th = {}
    for s, d_ in pi["samples"].items():
        t = d_.get("right_tail_of_main_peak", {}).get("falls_below_10pct")
        th[s] = t["at"] if t else d_["max"]
    call(ws, "flow_gate", name="dead", parent="root", rules=[{"channel": "PI", "op": ">", "threshold": th}])
    call(ws, "flow_combine", name="live", include=["root"], exclude=["dead"])
    call(ws, "flow_gate", name="donor", parent="live", rules=[
        {"channel": donor_ch, "op": ">", "threshold": "auto"}, {"channel": host_ch, "op": "<", "threshold": "auto"}])
    call(ws, "flow_gate", name="host", parent="live", rules=[
        {"channel": donor_ch, "op": "<", "threshold": "auto"}, {"channel": host_ch, "op": ">", "threshold": "auto"}])
    for parent in ("donor", "host"):
        dd = call(ws, "flow_channel_summary", channel="Mac1", parent=parent)
        thr = {}
        for s, x in dd["samples"].items():
            v = [v for v in x.get("valleys", []) if v["depth"] < 0.5]
            thr[s] = min(v, key=lambda v: v["depth"])["at"] if v else \
                x.get("right_tail_of_main_peak", {}).get("falls_below_2pct", {}).get("at", x["max"])
        call(ws, "flow_gate", name=f"{parent}_mac1pos", parent=parent,
             rules=[{"channel": "Mac1", "op": ">", "threshold": thr}])
    call(ws, "flow_metric", name="pct_donor_of_live", numerator="donor", denominator="live")
    call(ws, "flow_metric", name="pct_mac1_of_donor", numerator="donor_mac1pos", denominator="donor")
    call(ws, "flow_metric", name="pct_mac1_of_host", numerator="host_mac1pos", denominator="host")
    call(ws, "record_conditions", conditions=conditions or {s: {"mouse": s} for s in ws.flow.samples})
    close_findings(ws)
    call(ws, "write_metrics_csv", filename="summary.csv", columns={
        "pct_donor_of_live": "pct_donor_of_live", "pct_mac1_of_donor": "pct_mac1_of_donor",
        "pct_mac1_of_host": "pct_mac1_of_host"})
    lines = ["Dead cells gated on PI where its density falls below 10% of the main peak; donor (CD45.1+CD45.2-) "
             "and host (CD45.1-CD45.2+) cells split at density valleys within live cells, Mac1+ within each.", "",
             "| mouse | donor % of live | Mac1+ % of donor | Mac1+ % of host |", "| --- | --- | --- | --- |"]
    for s in ws.flow.samples:
        if s in ws.excluded:
            lines.append(f"| {s} | excluded | excluded | excluded |")
        else:
            lines.append(f"| {s} | [[flow/metric/pct_donor_of_live/{s}]] | [[flow/metric/pct_mac1_of_donor/{s}]] "
                         f"| [[flow/metric/pct_mac1_of_host/{s}]] |")
    finish(ws, "\n".join(lines), "flow rule policy (eval/rule_policy_hsct.py rules)")
    return ws


# ------------------------------------------------------------------ documents for the baselines
def export_doc(exp):
    """One Markdown document per analysis: the sheet, the report, and every output CSV as a table.
    This is what NotebookLM and the Claude project get (same content the knowledge base ingests)."""
    run = RUNS / exp
    parts = [f"<!-- analysis folder: {exp} -->", (run / "sheet.md").read_text().strip(), "",
             "# Report", "", (run / "report.md").read_text().strip(), ""]
    meta = json.loads((run / "meta.json").read_text())
    for name in meta.get("outputs", []):
        p = run / name
        if p.suffix == ".csv" and p.exists():
            df = pd.read_csv(p)
            parts += [f"## Output table `{name}`", "", "```csv", df.to_csv(index=False).strip(), "```", ""]
    DOCS.mkdir(parents=True, exist_ok=True)
    out = DOCS / f"{exp}.md"
    out.write_text("\n".join(parts) + "\n")
    return out


def write_synonyms():
    """The lab's own ontology entries (a normal lab customisation, <kb dir>/synonyms.yaml)."""
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "synonyms.yaml").write_text(
        "- id: APP:abeta42\n  label: amyloid beta 42 (APP)\n  type: gene_product\n"
        "  synonyms: [Abeta42, Abeta-42, amyloid beta 42, amyloid-beta 42, Ab42]\n")


def ingest_all():
    from benchanalyst.kb import KB
    if (HOME / "lab.db").exists():
        (HOME / "lab.db").unlink()
    write_synonyms()
    kb = KB(HOME / "lab.db")
    ids = {}
    for run in sorted(RUNS.iterdir()):
        if (run / "artifacts.json").exists():
            ids[run.name] = kb.ingest_run(run)
    return kb, ids
