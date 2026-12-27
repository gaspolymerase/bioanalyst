"""qPCR (RT-qPCR relative expression) on a RECENT paper: Nugent et al. 2025, Nature Methods.

Paper:   Patrick J. Nugent, Heungwon Park, Cynthia L. Wladyka, James N. Yelland, Sayantani Sinha,
         Katharine Y. Chen, Christine Bynum, Grace Quarterman, Stanley C. Lee, Andrew C. Hsieh,
         Arvind Rasi Subramaniam. "Decoding post-transcriptional regulatory networks by RNA-linked
         CRISPR screening in human cells." Nature Methods 22, 1237-1246 (2025).
DOI:     10.1038/s41592-025-02702-6
Data:    https://github.com/rasilab/nugent_2024 (MIT-licensed analysis repo accompanying the paper;
         codeload tarball reachable from the sandbox). Raw Bio-Rad CFX "Cq Results" exports plus the
         per-well sample sheets are under data/qpcr/<experiment>/ and analysis/qpcr/<fig>/annotations/.
         The paper's own source-data tables are under source_data/figure_s4a.csv, figure_s5c.csv,
         figure_s5d.csv (these are the published numbers behind Extended Data Figs. 4a, 5c, 5d).

What this validates. Three RT-qPCR panels, each a real Bio-Rad CFX Cq export (SYBR Green, CFX Opus /
CFX Duet) handed over with a sample sheet:
  s4a  NMD reporter validation: beta-globin PTC vs NTC reporter mRNA normalized to an mCherry-puro
       marker, across translation-inhibitor treatments (DMSO, 4E1RCat, SMG1i, eFT226). One 96-well plate.
  s5c  U937 cells, GCN1 vs FLUC sgRNAs, HHT dose (DMSO / 100 nM / 1 uM): EGR1 and JUN mRNA normalized
       to GAPDH. Two plates (plate 4 = JUN+GAPDH, plate 7 = EGR1+GAPDH); one outlier well (plate7 F07)
       dropped by the authors' script.
  s5d  Zaki/primary cells, GCN1 vs FLUC, HHT +/- kinase inhibitors (HHT, Nilotinib+HHT, Vemurafenib+HHT,
       GCN2iB+HHT): EGR1 and JUN normalized to GAPDH. Two plates (1, 6); outlier well plate1 E03 dropped.

The authors' method (Methods, "Quantitative PCR"; Schmittgen & Livak 2008): average technical replicate
Cq per (group, amplicon), normalize the target to the reference gene by dCt, and report -dCt on an
offset scale (their source-data column `norm_ct` = OFFSET - dCt, OFFSET = 10 for s5c, 5 for s5d,
-5 for s4a). We drive BioAnalyst's qpcr module (QpcrSession.relative_expression, method="livak", the
2^-dCt Schmittgen&Livak method the paper cites) and compare, per (group, amplicon):
  (1) the module's per-group mean target Cq  (expr.ct_target)  vs the paper's `CT` column, and
  (2) the module's dCt = Cq_target - Cq_reference  (expr.dct, Livak so log2 base = 1) rebuilt onto the
      paper's offset scale (OFFSET - dct)         vs the paper's `norm_ct` column.
No parameter is tuned: Livak, GAPDH/mCherry as reference, the outlier wells the paper's script removes
passed as exclude_wells, technical replicates averaged as the module does by default.

Accuracy = fraction of compared quantities that agree, where a mean-Cq quantity is OK at relative
error < 0.01 and a normalized-dCt quantity is OK at absolute difference < 0.05 Cq (a hundredth of a
cycle). A missing output file scores 0. Reference values are hard-coded below WITH their source
(the paper's source_data CSVs); build/module never read those CSVs.

Usage:
  RP_SCRATCH=/tmp/claude-0/s/571551301729/scratchpad/rp
  cd /home/user/bioanalyst && PYTHONPATH=. .venv/bin/python eval/recent_papers/qpcr_nugent2025.py fetch
  ... build ; ... module ; ... score <RUN_DIR> [--label NAME]
"""

import argparse
import json
import os
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import qpcr  # noqa: E402

TASK = "qpcr_nugent2025"
PAPER = "Nugent et al. 2025, Nature Methods 22:1237-1246"
DOI = "10.1038/s41592-025-02702-6"
YEAR = 2025
ASSAY = "qPCR (RT-qPCR relative expression)"
TARBALL = "https://codeload.github.com/rasilab/nugent_2024/tar.gz/HEAD"
ROWS384 = "ABCDEFGHIJKLMNOP"

SCRATCH = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW = SCRATCH / "raw" / TASK
TASKDIR = SCRATCH / "tasks" / TASK
MODDIR = SCRATCH / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"

# Each panel: data subdir, annotation file, reference gene, offset for norm_ct, grouping columns,
# outlier wells (as "plate<P>_<well>") the paper's script removes, and the source-data file name.
PANELS = {
    "s4a": dict(data="nmd_reporter_validation", ann="figs4_nmd_reporter_validation", ref="mCherry",
                offset=-5.0, by=["Treatment", "Reporter"], excl=[], src="figure_s4a.csv", single=True),
    "s5c": dict(data="u937_gcn1_hht", ann="figs5c_u937_gcn1_hht", ref="GAPDH",
                offset=10.0, by=["Treatment", "sgRNA"], excl=["plate7_F07"], src="figure_s5c.csv", single=False),
    "s5d": dict(data="zaki_gcn1_hht", ann="figs5d_zaki_gcn1_hht", ref="GAPDH",
                offset=5.0, by=["Treatment", "sgRNA"], excl=["plate6_E03"], src="figure_s5d.csv", single=False),
}


# --------------------------------------------------------------------------- fetch
def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    tgz = RAW / "nugent_2024.tar.gz"
    if not tgz.exists():
        urllib.request.urlretrieve(TARBALL, tgz)
    want = ("/data/qpcr/", "/analysis/qpcr/", "/source_data/figure_s4a.csv",
            "/source_data/figure_s5c.csv", "/source_data/figure_s5d.csv")
    with tarfile.open(tgz) as tf:
        for m in tf.getmembers():
            if m.isfile() and any(w in m.name for w in want) and m.name.endswith(".csv"):
                rel = m.name.split("/", 1)[1]
                dest = RAW / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(m) as fh:
                    dest.write_bytes(fh.read())
    n = len(list(RAW.rglob("*.csv")))
    print(f"fetch: {n} CSVs under {RAW}")


def _plate_files(panel):
    d = RAW / "data" / "qpcr" / PANELS[panel]["data"]
    return sorted(d.glob("*.csv"))


def _plate_num(fname):
    m = re.search(r"plate(\d+)", fname)
    return m.group(1) if m else "1"


def _merged_rows(panel):
    """Join the CFX Cq export(s) with the sample sheet into per-well rows, mapping multiple 96-well
    plates onto a single 384-well layout (plate k -> rows shifted by 8*k) so each well id is unique."""
    cfg = PANELS[panel]
    ann = pd.read_csv(RAW / "analysis" / "qpcr" / cfg["ann"] / "annotations" / "sampleannotations.csv").astype(str)
    plates = [_plate_num(f.name) for f in _plate_files(panel)] if not cfg["single"] else ["1"]
    rows = []
    for pi, f in enumerate(_plate_files(panel)):
        plate = _plate_num(f.name)
        d = pd.read_csv(f)
        for _, r in d.iterrows():
            q = ann[(ann.Well == str(r.Well)) & (ann.Plate == plate)] if "Plate" in ann.columns \
                else ann[ann.Well == str(r.Well)]
            if not len(q):
                continue
            a = q.iloc[0]
            m = re.match(r"([A-Ha-h])0*(\d+)", str(r.Well))
            nr = ROWS384[ROWS384.index(m.group(1).upper()) + 8 * pi]
            sample = "__".join(str(a[c]) for c in cfg["by"])
            rows.append({"well": f"{nr}{int(m.group(2))}", "sample": sample, "target": a.Amplicon,
                         "ct": r.Cq, "orig": f"plate{plate}_{r.Well}"})
    return rows


# --------------------------------------------------------------------------- build
SHEET = """# RT-qPCR relative-expression task ({panel}: {descr})

`cfx_cq.csv` is a Bio-Rad CFX "Quantification Cq Results" export (SYBR Green): one row per well with
columns Well Position, Sample Name (group), Target Name (amplicon), Task and CT (the quantification
cycle Cq; blank = not detected). {plate_note} `samples.csv` repeats the same Well/Sample/Target as the
sheet the bench handed over. {excl_note}

Each group was run in technical replicate for {targets} and for the reference gene {ref}. Average the
technical-replicate Cq per group and amplicon, then normalize each target to {ref} by delta-Cq
(Cq_target - Cq_{ref}) using the 2^-delta-Cq method (Schmittgen & Livak 2008). Report, per group and
target gene (excluding {ref}): the mean target Cq, and the reference-normalized value on the scale
`{offset:g} - deltaCq`.

Write `qpcr_groups.csv` with columns `group,target,mean_ct,norm_value` (one row per group x target
gene, {ref} itself excluded; group written exactly as the Sample Name; mean_ct = mean target Cq;
norm_value = {offset:g} minus the group's delta-Cq). Note any wells you drop and why.
"""
DESCR = {"s4a": "NMD beta-globin reporter, PTC vs NTC, normalized to mCherry",
         "s5c": "U937 GCN1/FLUC HHT dose, EGR1 & JUN normalized to GAPDH",
         "s5d": "GCN1/FLUC HHT +/- kinase inhibitors, EGR1 & JUN normalized to GAPDH"}


def build():
    for panel, cfg in PANELS.items():
        d = TASKDIR / panel
        d.mkdir(parents=True, exist_ok=True)
        rows = _merged_rows(panel)
        exp = pd.DataFrame([{"Well Position": x["well"], "Sample Name": x["sample"],
                             "Target Name": x["target"], "Task": "UNKNOWN", "CT": x["ct"]} for x in rows])
        with open(d / "cfx_cq.csv", "w") as fh:
            fh.write("* Bio-Rad CFX Quantification Cq Results (two 96-well plates mapped to one 384 layout; "
                     "see qpcr_nugent2025.py)\n\n[Results]\n")
            exp.to_csv(fh, index=False)
        exp[["Well Position", "Sample Name", "Target Name"]].to_csv(d / "samples.csv", index=False)
        targets = sorted({x["target"] for x in rows if x["target"] != cfg["ref"]})
        plate_note = ("Two plates were run and are stacked into one 384-well layout here (plate 1 in rows "
                      "A-H, plate 2 in rows I-P)." if not cfg["single"] else "One 96-well plate.")
        excl_note = ("" if not cfg["excl"] else
                     "One or more wells were flagged as technical outliers at the bench; decide on them by "
                     "replicate agreement.")
        (d / "task.md").write_text(SHEET.format(
            panel=panel, descr=DESCR[panel], plate_note=plate_note, excl_note=excl_note,
            targets=" and ".join(targets), ref=cfg["ref"], offset=cfg["offset"]))
    print(f"build: wrote task folders under {TASKDIR}")


# --------------------------------------------------------------------------- module
def _run_panel(panel):
    cfg = PANELS[panel]
    d = TASKDIR / panel
    rows = _merged_rows(panel)
    orig2well = {x["orig"]: x["well"] for x in rows}
    excl = {orig2well[o]: "technical outlier (paper's script)" for o in cfg["excl"] if o in orig2well}
    s = qpcr.QpcrSession(ArtifactStore(MODDIR / panel / "run"))
    s.load(["cfx_cq.csv"], lambda n: d / n, exclude_wells=excl)
    ctrl = [x for x in s.sample_names()]  # control group is only needed for fold change, not compared here
    # a reference control group just to let relative_expression run; dct/ct_target do not depend on it
    ctrl = [x for x in s.sample_names() if x.startswith("DMSO__") or x.startswith("HHT__")] or ctrl[:1]
    s.relative_expression([cfg["ref"]], control_samples=ctrl, method="livak")
    e = s.expr.copy()
    out = []
    for _, r in e.iterrows():
        if not pd.notna(r.get("dct")):
            continue
        out.append({"group": r["sample"], "target": r["target"],
                    "mean_ct": round(float(r["ct_target"]), 4),
                    "norm_value": round(cfg["offset"] - float(r["dct"]), 4)})
    return pd.DataFrame(out)


def module():
    MODDIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for panel in PANELS:
        g = _run_panel(panel)
        g.insert(0, "panel", panel)
        frames.append(g)
    allg = pd.concat(frames, ignore_index=True)
    allg.to_csv(MODDIR / "qpcr_groups.csv", index=False)
    print(f"module: wrote {MODDIR/'qpcr_groups.csv'} ({len(allg)} rows)")
    sc = score(str(MODDIR), label="module")
    print(json.dumps(sc, indent=2))


# --------------------------------------------------------------------------- references + score
def _references():
    """Reference table built from the paper's source_data CSVs (Extended Data Figs. 4a/5c/5d). These
    numbers are the published values; build/module never read these files. For each panel we store the
    `group` key (join of the `by` columns, matching the module's Sample Name), target, the published
    mean target Cq (`CT`) and the published normalized value (`norm_ct`)."""
    refs = []
    for panel, cfg in PANELS.items():
        src = RAW / "source_data" / cfg["src"]
        if not src.exists():
            continue
        df = pd.read_csv(src)
        for _, r in df.iterrows():
            group = "__".join(str(r[c]) for c in cfg["by"])
            refs.append({"panel": panel, "group": group, "target": str(r["Amplicon"]),
                         "ct": float(r["CT"]), "norm": float(r["norm_ct"]),
                         "source": f"Nugent 2025 source_data/{cfg['src']} (Extended Data Fig. {panel[1:]})"})
    return refs


def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def score(run, label="module"):
    refs = _references()
    got = _read(run, "qpcr_groups.csv")
    quantities = []
    if got is None or refs == []:
        acc = 0.0
    else:
        got["key"] = got["group"].astype(str) + "||" + got["target"].astype(str)
        gm = {k: v for k, v in zip(got["key"], got["mean_ct"])}
        gn = {k: v for k, v in zip(got["key"], got["norm_value"])}
        ok = 0
        for r in refs:
            key = r["group"] + "||" + r["target"]
            # mean target Cq: relative error
            got_ct = gm.get(key)
            rel = None if got_ct is None else abs(got_ct - r["ct"]) / abs(r["ct"])
            ct_ok = rel is not None and rel < 0.01
            quantities.append({"quantity": f"{r['panel']} {r['group']} {r['target']} mean Cq",
                               "reference": round(r["ct"], 4), "got": got_ct,
                               "rel_err": None if rel is None else round(rel, 5),
                               "ok": bool(ct_ok), "source": r["source"]})
            # normalized value: absolute Cq difference
            got_nv = gn.get(key)
            dif = None if got_nv is None else abs(got_nv - r["norm"])
            nv_ok = dif is not None and dif < 0.05
            quantities.append({"quantity": f"{r['panel']} {r['group']} {r['target']} norm (offset-dCt)",
                               "reference": round(r["norm"], 4), "got": got_nv,
                               "diff": None if dif is None else round(dif, 5),
                               "ok": bool(nv_ok), "source": r["source"]})
            ok += int(ct_ok) + int(nv_ok)
        acc = ok / len(quantities) if quantities else 0.0
    out = {"task": TASK, "paper": PAPER, "doi": DOI, "year": YEAR, "assay": ASSAY,
           "accuracy": round(acc, 4), "quantities": quantities,
           "notes": ("BioAnalyst qpcr.QpcrSession.relative_expression (Livak), GAPDH/mCherry reference, "
                     "technical replicates averaged, outlier wells excluded as the paper's script does. "
                     "mean-Cq OK at rel.err<0.01, normalized-dCt OK at abs diff<0.05 Cq. Real Bio-Rad CFX "
                     "Cq exports; published numbers from the paper's source_data.")}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(out, indent=2))
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    sub.add_parser("build")
    sub.add_parser("module")
    sp = sub.add_parser("score")
    sp.add_argument("run")
    sp.add_argument("--label", default="module")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        module()
    elif a.cmd == "score":
        print(json.dumps(score(a.run, a.label), indent=2))


if __name__ == "__main__":
    main()
