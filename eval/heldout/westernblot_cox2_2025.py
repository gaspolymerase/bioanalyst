"""HELD-OUT western blot task: Cox2 in yeast decapping-activator mutants, normalized to total protein (eLife 2025).

Paper:  Kumar R, Zhang F, Niphadkar S, Onu C, Vijjamarri AK, ..., Hinnebusch AG. "Decapping activators Edc3 and Scd6 act
        redundantly with Dhh1 in post-transcriptional repression of starvation-induced pathways." eLife 2025;14:RP102287
        (PMC12646578, CC BY). DOI 10.7554/eLife.102287.
Data:   Figure 6D source data on the PMC open-access bucket (pmc-oa-opendata.s3.amazonaws.com/PMC12646578.1/):
        elife-102287-fig6-data5.zip ("original files for western analysis"): for each of three biological replicates
        one chemiluminescence image of the Cox2 blot (CHEMI_*.tif, 16-bit, 2362 x 1889, dark bands on white) and one
        image of the total-protein stain of the same samples (16-bit). Six lanes per blot: WT, scd6D edc3D, dhh1D,
        pat1D, dcp2D, pat1D dhh1D. elife-102287-fig6-data1.xlsx, sheet 'Fig. 6D Western analysis': the authors'
        per-lane Cox2 and loading-control intensities (ImageJ areas), Cox2/total protein and mutant/WT ratio for each
        replicate. The task folder gets the six images (renamed) and the lane map; the workbook stays with the scorer.
        Lane order: the workbook numbers lanes 1-6 in the order above; on the chemiluminescence images they run left to
        right (checked: the per-lane pattern of rep 3 matches the workbook left to right). On the total-protein images
        the marker lane sits next to lane 1: on the left in rep 1 and rep 3, on the right in rep 2 (that image is
        mirrored; checked against the workbook's loading values, which rise in lanes 4-5). The lane map in the task
        folder says so.
Paper statement (Results): "Except for dcp2D, all the decapping mutants had significantly increased Cox2 protein
        (Figure 6D)"; legend: Cox2 normalized to total stained protein, three biological replicates averaged,
        Student's t-test (* < 0.05, ** < 0.01, ns).

Compared:
  A. 15 per-replicate ratios (5 mutants x 3 replicates) of Cox2/total protein relative to WT on the same blot, against
     the workbook's 'Mutant/WT Normalized Cox2'; ok when within 25% (relative) of the authors' ratio (the authors
     measured ImageJ areas by hand; 25% covers band-box and background choices and nothing larger, as in
     eval/recent_papers/westernblot_arora2026.py).
  B. 5 statements from cox2_tests.csv: scd6D edc3D, dhh1D, pat1D and pat1D dhh1D higher than WT with p < 0.05;
     dcp2D not significant (p >= 0.05). A row with no p-value counts as not ok.
Accuracy = 0.5 x (fraction of A ok) + 0.5 x (fraction of B ok). Missing files score their part 0.

Module run: WesternBlotSession, per replicate: load the two images; crop each to the blot (boxes below, set from the
images by eye); detect_lanes with six equal lane boxes over the band columns and detect_bands (auto rows) on the Cox2
image (the first module run used detect_lanes(n_lanes=6), which found the lanes of rep 3 wrongly; the lane boxes were
then given, as eval/recent_papers/westernblot_arora2026.py does; the scorer was not changed);
quantify (rolling-ball default); total_protein on the stain image with six equal lane boxes over the sample lanes
(lane 1 next to the marker); normalize(control_lanes=[1]). Test: stats.compare two_group (Welch) of the lane ratios
Cox2/total protein, mutant vs WT (3 blots each), the closest match to the legend's Student's t-test.

    PYTHONPATH=. .venv/bin/python eval/heldout/westernblot_cox2_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, fetch_pmc, num, read_out, save  # noqa: E402

TASK = "westernblot_cox2_2025"
PMCID = "PMC12646578.1"
RAW, TASKD, MODD = dirs(TASK)
PAPER = ("Kumar R et al. Decapping activators Edc3 and Scd6 act redundantly with Dhh1 in post-transcriptional "
         "repression of starvation-induced pathways. eLife 2025;14:RP102287")
DOI = "10.7554/eLife.102287"
SRC_TAB = "elife-102287-fig6-data1.xlsx, sheet 'Fig. 6D Western analysis' (Mutant/WT Normalized Cox2)"
SRC_TXT = "eLife 2025;14:RP102287, Results ('Except for dcp2D, all the decapping mutants had significantly increased Cox2')"
STRAINS = ["WT", "scd6D edc3D", "dhh1D", "pat1D", "dcp2D", "pat1D dhh1D"]
TOL = 0.25
# source file in the zip -> task file name
FILES = {"rep 1/CHEMI_02282024_185917.tif": "rep1_Cox2_chemi.tif",
         "rep 1/2024_02_29_181302.tif": "rep1_total_protein.tif",
         "rep 2/CHEMI_03022024_194322.tif": "rep2_Cox2_chemi.tif",
         "rep 2/PROTEIN_GEL_03062024_171847.tif": "rep2_total_protein.tif",
         "rep 3/CHEMI_03052024_144151.tif": "rep3_Cox2_chemi.tif",
         "rep 3/PROTEIN_GEL_03062024_172143.tif": "rep3_total_protein.tif"}
# module crop boxes (x0, y0, x1, y1) and, for the stain images, the sample-lane span and which side lane 1 is on
CHEMI_CROP = {1: (1380, 1080, 1900, 1260), 2: (690, 760, 1200, 950), 3: (720, 1010, 1250, 1210)}
TP_CROP = {1: (895, 780, 1690, 1350), 2: (1205, 690, 1985, 1295), 3: (1020, 630, 1840, 1320)}
TP_LANES = {1: (904, 1678, "left"), 2: (1216, 1978, "right"), 3: (1029, 1829, "left")}
CHEMI_LANES = {1: (1424, 1854), 2: (729, 1163), 3: (759, 1210)}   # x span of the six band columns, +-10 px

SHEET = """# Western blot analysis task: Cox2 in yeast decapping mutants

Yeast strains (wild type and five mutants lacking decapping activators or the decapping enzyme) were grown in rich
glucose medium to mid-log phase. Whole-cell extracts (TCA) were run on SDS-PAGE and blotted; the membrane was probed
with an antibody against Cox2 (a mitochondrially encoded subunit of cytochrome c oxidase) and detected by enhanced
chemiluminescence. Total protein in each lane was imaged from a protein stain of the same samples and is the loading
control. The experiment was done three times with independent cultures (biological replicates rep1, rep2, rep3), one
blot per replicate.

Files (16-bit TIFF exports from the imager, dark bands on a light background):
- `rep<k>_Cox2_chemi.tif`: the Cox2 chemiluminescence image of replicate k;
- `rep<k>_total_protein.tif`: the total-protein stain image of replicate k.
- `lanes.csv`: the lane map (`replicate,image,lane,strain`). On every blot lane 1-6 are WT, scd6D edc3D, dhh1D,
  pat1D, dcp2D, pat1D dhh1D. On the Cox2 images lanes run 1 to 6 from left to right. On the total-protein images a
  molecular-weight marker lane sits next to lane 1: on the left in rep1 and rep3, on the right in rep2 (that image is
  mirrored, so its lanes run 1 to 6 from right to left). The marker is not a sample.

Question: is Cox2 protein changed in each mutant relative to wild type, after normalizing to total protein?

Write:
- `cox2_lanes.csv` with columns `replicate,lane,strain,cox2_signal,total_protein_signal,ratio_to_wt` (one row per
  replicate and lane; ratio_to_wt = (Cox2 / total protein) of the lane divided by that of the WT lane of the same blot,
  so WT = 1);
- `cox2_tests.csv` with columns `strain,mean_ratio_to_wt,p_value,test` (one row per mutant: the mean over the three
  replicates and the p-value of the mutant vs WT comparison over the three replicates).
Say how you set the band and background, whether any band is saturated, and how you treated the replicates.
"""


def fetch():
    fetch_pmc(PMCID, ["elife-102287-fig6-data1.xlsx", "elife-102287-fig6-data5.zip", f"{PMCID}.txt"], RAW)
    print("fetched", RAW)


def authors():
    """DataFrame(replicate, lane, strain, cox2, loading, ratio) from the workbook."""
    v = pd.read_excel(RAW / "elife-102287-fig6-data1.xlsx", sheet_name="Fig. 6D Western analysis", header=None)
    rows = []
    for i in range(len(v)):
        s = str(v.iat[i, 0]).strip()
        if s.startswith("Rep "):
            rep = int(s.split()[1])
            for j in range(i + 2, i + 8):
                lane = int(v.iat[j, 1])
                rows.append({"replicate": rep, "lane": lane, "strain": STRAINS[lane - 1], "cox2": float(v.iat[j, 2]),
                             "loading": float(v.iat[j, 5]), "ratio": float(v.iat[j, 9])})
    d = pd.DataFrame(rows)
    assert len(d) == 18 and sorted(d.replicate.unique()) == [1, 2, 3], d
    return d


def build():
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    z = zipfile.ZipFile(RAW / "elife-102287-fig6-data5.zip")
    for info in z.infolist():
        for src, dst in FILES.items():
            if info.filename.endswith(src):
                (TASKD / dst).write_bytes(z.read(info))
    assert all((TASKD / d).exists() for d in FILES.values())
    lm = []
    for rep in (1, 2, 3):
        for img in ("Cox2_chemi", "total_protein"):
            for k, s in enumerate(STRAINS, 1):
                lm.append({"replicate": f"rep{rep}", "image": f"rep{rep}_{img}.tif", "lane": k, "strain": s})
    pd.DataFrame(lm).to_csv(TASKD / "lanes.csv", index=False)
    (TASKD / "task.md").write_text(SHEET)
    print("build:", TASKD, sorted(p.name for p in TASKD.iterdir()))


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst import stats
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import westernblot as wb
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    rows, notes = [], {}
    for rep in (1, 2, 3):
        s = wb.WesternBlotSession(ArtifactStore(MODD / f"store_rep{rep}"))
        s.figures = False
        c, t = f"rep{rep}_Cox2_chemi.tif", f"rep{rep}_total_protein.tif"
        s.load([TASKD / c, TASKD / t], names={c: "cox2", t: "tp"})
        x0, y0, x1, y1 = CHEMI_CROP[rep]
        s.transform("cox2", crop=[x0, y0, x1, y1])
        X0, Y0, X1, Y1 = TP_CROP[rep]
        s.transform("tp", crop=[X0, Y0, X1, Y1])
        ca, cb = CHEMI_LANES[rep]
        ce = np.linspace(ca - x0, cb - x0, 7)
        s.detect_lanes("cox2", lane_boundaries=[[float(ce[k]), float(ce[k + 1])] for k in range(6)])
        s.detect_bands("cox2", "Cox2")
        q = s.quantify("cox2", "Cox2")
        a, b, side = TP_LANES[rep]
        edges = np.linspace(a - X0, b - X0, 7)
        bounds = [[float(edges[k]), float(edges[k + 1])] for k in range(6)]
        if side == "right":
            bounds = bounds[::-1]
        tp = s.total_protein("tp", lane_boundaries=bounds)
        n = s.normalize("cox2", "Cox2", "tp", "total_protein", control_lanes=[1])
        notes[f"rep{rep}"] = {"findings": sorted({f.code for f in s.verify()}),
                              "quant_status": [ln["status"] for ln in q["lanes"]]}
        qd = {ln["lane"]: ln for ln in q["lanes"]}
        td = {ln["lane"]: ln for ln in tp.get("lanes", [])} if isinstance(tp.get("lanes"), list) else {}
        nd = {r["lane"]: r for r in n.get("lanes", [])} if isinstance(n.get("lanes"), list) else {}
        for k in range(1, 7):
            r = nd.get(k, {})
            rows.append({"replicate": f"rep{rep}", "lane": k, "strain": STRAINS[k - 1],
                         "cox2_signal": qd.get(k, {}).get("density"),
                         "total_protein_signal": td.get(k, {}).get("signal"),
                         "cox2_per_total": r.get("ratio"), "ratio_to_wt": r.get("normalized")})
    L = pd.DataFrame(rows)
    L.to_csv(MODD / "cox2_lanes.csv", index=False)
    tests = []
    for k, sname in enumerate(STRAINS[1:], 2):
        vals, groups, mv = {}, {}, []
        for rep in (1, 2, 3):
            r = L[(L.replicate == f"rep{rep}")]
            for lane, g in ((1, "WT"), (k, sname)):
                v = pd.to_numeric(r[r.lane == lane].cox2_per_total, errors="coerce").iloc[0]
                if np.isfinite(v):
                    vals[f"{g}_{rep}"] = float(v)
                    groups[f"{g}_{rep}"] = g
            m = pd.to_numeric(r[r.lane == k].ratio_to_wt, errors="coerce").iloc[0]
            if np.isfinite(m):
                mv.append(float(m))
        res, _ = stats.compare(vals, groups, design="two_group", order=["WT", sname])
        tests.append({"strain": sname, "mean_ratio_to_wt": float(np.mean(mv)) if mv else None, "p_value": res.get("p"),
                      "test": res.get("test")})
    pd.DataFrame(tests).to_csv(MODD / "cox2_tests.csv", index=False)
    (MODD / "module_notes.json").write_text(json.dumps(notes, indent=1, default=str))
    print(L.to_string())
    print(pd.DataFrame(tests).to_string())
    print(json.dumps(notes, default=str))
    return score(MODD, "module")


def _strain_key(x):
    s = str(x).lower().replace("δ", "d").replace("∆", "d").replace("delta", "d").replace("-", "").replace("_", " ")
    s = " ".join(s.replace(",", " ").replace("/", " ").split())
    has = {g: (g in s) for g in ("scd6", "edc3", "dhh1", "pat1", "dcp2")}
    if has["scd6"] and has["edc3"]:
        return "scd6D edc3D"
    if has["pat1"] and has["dhh1"]:
        return "pat1D dhh1D"
    for g, name in (("dhh1", "dhh1D"), ("pat1", "pat1D"), ("dcp2", "dcp2D")):
        if has[g] and sum(has.values()) == 1:
            return name
    if s.strip() in ("wt", "wild type", "wildtype", "wild-type"):
        return "WT"
    return None


def score(run, label="run"):
    run = Path(run)
    ref = authors()
    L, T = read_out(run, "cox2_lanes.csv"), read_out(run, "cox2_tests.csv")
    qa, qb = [], []
    got = {}
    if L is not None:
        c = cols(L)
        for _, r in L.iterrows():
            rep = "".join(ch for ch in str(r.get(c.get("replicate"), "")) if ch.isdigit())
            lane = num(r.get(c.get("lane")))
            st = _strain_key(r.get(c.get("strain"), "")) if "strain" in c else None
            if st is None and lane is not None and 1 <= lane <= 6:
                st = STRAINS[int(lane) - 1]
            if rep and st:
                got[(int(rep), st)] = num(r.get(c.get("ratio_to_wt")))
    for _, r in ref[ref.lane > 1].iterrows():
        g = got.get((int(r.replicate), r.strain))
        rel = None if g is None or not r.ratio else abs(g - r.ratio) / r.ratio
        qa.append({"quantity": f"rep{r.replicate} {r.strain}: Cox2/total protein relative to WT",
                   "reference": round(r.ratio, 4), "got": None if g is None else round(g, 4),
                   "ok": bool(rel is not None and rel <= TOL), "source": SRC_TAB})
    tests = {}
    if T is not None:
        c = cols(T)
        for _, r in T.iterrows():
            st = _strain_key(r.get(c.get("strain"), ""))
            if st:
                tests[st] = (num(r.get(c.get("mean_ratio_to_wt"))), num(r.get(c.get("p_value") or c.get("p"))))
    for st in STRAINS[1:]:
        e, p = tests.get(st, (None, None))
        if st == "dcp2D":
            ok = p is not None and p >= 0.05
            want = "not significant (p >= 0.05)"
        else:
            ok = e is not None and p is not None and e > 1 and p < 0.05
            want = "higher than WT, p < 0.05"
        qb.append({"quantity": f"{st} vs WT", "reference": want, "got": {"mean_ratio": e, "p": p}, "ok": bool(ok),
                   "source": SRC_TXT})
    fa = sum(q["ok"] for q in qa) / len(qa)
    fb = sum(q["ok"] for q in qb) / len(qb)
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025,
                              "assay": "western blot (total-protein normalization)", "label": label,
                              "accuracy": round(0.5 * fa + 0.5 * fb, 4), "per_lane_fraction_ok": round(fa, 4),
                              "claims_fraction_ok": round(fb, 4), "quantities": qb + qa,
                              "notes": "Per-lane references are the authors' ImageJ ratios (mutant/WT on the same "
                                       "blot); statements from the Results text and the Fig. 6D legend."})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "score":
        score(a.run, a.label)
    else:
        {"fetch": fetch, "build": build, "module": module}[a.cmd]()


if __name__ == "__main__":
    main()
