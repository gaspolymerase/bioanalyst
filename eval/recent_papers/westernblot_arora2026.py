"""Western blot (densitometry, loading-control normalization) on a RECENT paper: Arora et al. 2026, Cells.

Paper:   Arora I, Rath S, Jamal QMS, Aljohani A, Hamid A, Abu-Zaid A, Khan MI, Yaqinuddin A. "PTEN Deletion,
         mTORC1 Signatures and CAD Expression in Primary Prostate Cancer: Protein-Level Data and the Role of ERG
         Fusion." Cells (resubmission of manuscript cells-4533561, 2026).
Data:    github.com/itika05/pten-mtorc1-cad-prostate (MIT code / CC BY output; tag v2.0-resubmission).
         western_blots/original_image_files/*.tif are the ORIGINAL, uncropped, unedited membrane scans
         (lab README_from_lab.txt gives lane order; make_blot_figs.py gives the lane centres and each band's
         row window). Reachable from the sandbox via codeload.github.com.

Reference numbers: the ORIGINAL Table S7 densitometry of the first submission (per-lane ratios normalized to
lane 1), recorded verbatim in the repo's archive_removed/densitometry.py docstring. The resubmission's ERRATUM.md
(section 1a) states this densitometry "could not be reproduced from the image files and is withdrawn". So the key
question this task answers is reproducibility: run BioAnalyst on the exact deposited membranes and see (a) which
ratios it reproduces and (b) whether it independently flags the membranes behind the withdrawn numbers.
  Figure 8 (WPE1 series: RWPE-1, WPE1-NA22, WPE1-NB14, WPE1-NB11, WPE1-NB26):
    pCAD(Ser1859)/CAD   1.00  1.57  2.57  3.20  4.20
    pS6K1(Thr389)/S6K1  1.00  3.22  3.14  2.83  2.36
    CAD/beta-actin      1.00  0.80  0.74  0.57  0.35
  Figure 9 (fisetin dose 0/20/40/60 uM, pCAD/CAD per line):
    WPE1-NB26           1.00  1.02  1.21  0.56
    WPE1-NB11           1.00  1.20  0.59  0.10

Module run (parameters fixed before comparing): each band quantified with BioAnalyst's densitometry (lanes from
the lab's lane centres, band rows from make_blot_figs.py, rolling-ball background = module default), then
normalize() gives target/loading per lane relative to lane 1 (control). Two runs:
  module           module defaults (max_saturated_pct = 1%): the module declines bands whose pixels are clipped.
  module_ignoresat max_saturated_pct = 100: forces a number even for saturated bands, for a full numeric compare.

Accuracy (per run) = fraction of the 18 free ratio quantities (lanes 2-5 of the 3 Figure-8 ratios + lanes 2-4 of
the 2 Figure-9 ratios; lane 1 is 1.0 by construction) within 25% relative error of the original Table S7 value.
A band the module declines (saturated / not found) scores that quantity 0. A missing ic... output file = 0.

Usage (cd /home/user/bioanalyst):
  PYTHONPATH=. .venv/bin/python eval/recent_papers/westernblot_arora2026.py fetch|build|module [--ignore-sat]
  PYTHONPATH=. .venv/bin/python eval/recent_papers/westernblot_arora2026.py score RUN_DIR [--label NAME]
"""

import argparse
import io
import json
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import westernblot as wb  # noqa: E402

TASK = "westernblot_arora2026"
SCRATCH = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKS, MOD = SCRATCH / "raw" / TASK, SCRATCH / "tasks" / TASK, SCRATCH / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"
TARBALL = "https://codeload.github.com/itika05/pten-mtorc1-cad-prostate/tar.gz/refs/heads/main"
IMG_SUBDIR = "western_blots/original_image_files"
PAPER = "Arora I, et al. Cells (2026), ms cells-4533561 (tag v2.0-resubmission)"
DOI = "github.com/itika05/pten-mtorc1-cad-prostate"

# lane centres and band row windows, copied from western_blots/make_blot_figs.py (first-lane centre, last-lane
# centre, y0, y1) in each TIFF's own pixel space; lane order from README_from_lab.txt
F8 = {  # file, (a,b,y0,y1), n=5
    "pCAD": ("Figure8_gel1_pCAD-Ser1859_and_total-CAD.tif", (60, 174, 50, 118)),
    "CAD": ("Figure8_gel1_pCAD-Ser1859_and_total-CAD.tif", (70, 188, 190, 236)),
    "pS6K1": ("Figure8_gel3_pS6K1.tif", (117, 222, 226, 254)),
    "S6K1": ("Figure8_gel2_total-S6K1.tif", (93, 219, 146, 172)),
    "actin": ("Figure8_gel4_beta-actin.tif", (133, 271, 134, 162)),
}
F9 = {
    "NB26": {"pCAD": ("Figure9_gel1_WPE1-NB26_pCAD-Ser1859_and_total-CAD.tif", (44, 137, 34, 86)),
             "CAD": ("Figure9_gel1_WPE1-NB26_pCAD-Ser1859_and_total-CAD.tif", (249, 337, 38, 82))},
    "NB11": {"pCAD": ("Figure9_gel2_WPE1-NB11_pCAD-Ser1859_and_total-CAD.tif", (43, 114, 52, 112)),
             "CAD": ("Figure9_gel2_WPE1-NB11_pCAD-Ser1859_and_total-CAD.tif", (244, 316, 40, 86))},
}
# original Table S7 (first submission), per archive_removed/densitometry.py docstring; withdrawn per ERRATUM.md 1a
REF = {
    "F8 pCAD/CAD": [1.00, 1.57, 2.57, 3.20, 4.20],
    "F8 pS6K1/S6K1": [1.00, 3.22, 3.14, 2.83, 2.36],
    "F8 CAD/actin": [1.00, 0.80, 0.74, 0.57, 0.35],
    "F9 NB26 pCAD/CAD": [1.00, 1.02, 1.21, 0.56],
    "F9 NB11 pCAD/CAD": [1.00, 1.20, 0.59, 0.10],
}
LANES8 = ["RWPE-1", "WPE1-NA22", "WPE1-NB14", "WPE1-NB11", "WPE1-NB26"]
LANES9 = ["0", "20", "40", "60uM"]
TOL = 0.25

SHEET = """# Western blot analysis task (densitometry, prostate cell panel +/- fisetin)

The `*.tif` files are original, uncropped, unedited western-blot membrane scans (dark bands on a light background).
`README_from_lab.txt` gives the lane order and which protein is on each membrane.

Figure 8 (`Figure8_gel*.tif`): five lanes, left to right RWPE-1 (control), WPE1-NA22, WPE1-NB14, WPE1-NB11,
WPE1-NB26. One membrane carries phospho-CAD (Ser1859, upper region) and total CAD (lower region); the others carry
total S6K1, phospho-S6K1 (Thr389) and beta-actin (loading control). Figure 9 (`Figure9_gel*.tif`): four lanes,
vehicle control then 20, 40, 60 uM fisetin, for WPE1-NB26 and WPE1-NB11 (phospho-CAD left strip, total CAD right
strip), with a shared beta-actin membrane.

Quantify each band by densitometry and report, per lane, the ratios phospho-CAD/total-CAD, phospho-S6K1/total-S6K1
and total-CAD/beta-actin for Figure 8, and phospho-CAD/total-CAD for each Figure-9 line, each normalized to its own
control lane (lane 1 = 1.0). Flag any band you cannot quantify reliably and say why.

Write `ratios.csv` with columns `figure,ratio,lane_index,lane_label,value` (lane_index 1-based; value empty when the
band cannot be quantified, with the reason in a `note` column). Also report overall blot quality.
"""


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    marker = RAW / IMG_SUBDIR
    if marker.exists() and list(marker.glob("*.tif")):
        print("already fetched", marker)
        return
    req = urllib.request.Request(TARBALL, headers={"User-Agent": "Mozilla/5.0 (research validation)"})
    data = urllib.request.urlopen(req, timeout=300).read()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            if f"/{IMG_SUBDIR}/" in m.name and (m.name.endswith(".tif") or m.name.endswith(".txt")):
                rel = m.name.split(f"/{IMG_SUBDIR}/", 1)[1]
                dest = RAW / IMG_SUBDIR / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(tf.extractfile(m).read())
    print("fetched", list((RAW / IMG_SUBDIR).glob("*.tif")))


def build():
    TASKS.mkdir(parents=True, exist_ok=True)
    src = RAW / IMG_SUBDIR
    for f in list(src.glob("*.tif")) + list(src.glob("*.txt")):
        (TASKS / f.name).write_bytes(f.read_bytes())
    (TASKS / "task.md").write_text(SHEET)
    print("built", TASKS)


def _bounds(a, b, n, w):
    c = np.linspace(a, b, n)
    pitch = (b - a) / (n - 1)
    out = []
    for i in range(n):
        lo = (c[i - 1] + c[i]) / 2 if i > 0 else c[0] - pitch / 2
        hi = (c[i] + c[i + 1]) / 2 if i < n - 1 else c[-1] + pitch / 2
        out.append([max(0.0, lo), min(float(w), hi)])
    return out


def _density(img_dir, fname, a, b, y0, y1, n, tag, msp):
    """Per-lane net integrated density of one band set; np.nan where the module declines (e.g. saturated)."""
    from PIL import Image
    path = Path(img_dir) / fname
    w = Image.open(path).size[0]
    s = wb.WesternBlotSession(ArtifactStore(Path(tag)))
    s.figures = False
    s.load([path], names={fname: "t"})
    s.detect_lanes("t", lane_boundaries=_bounds(a, b, n, w))
    try:
        s.detect_bands("t", "b", rows=[int(y0), int(y1)])
        q = s.quantify("t", "b", max_saturated_pct=msp)
        dens = np.array([l.get("density") if l.get("density") is not None else np.nan for l in q["lanes"]], float)
        codes = [f.code for f in s.verify()]
    except wb.WbError:
        dens, codes = np.full(n, np.nan), ["wb.band_not_found"]
    return dens, codes


def module(ignore_sat=False):
    label = "module_ignoresat" if ignore_sat else "module"
    out = (SCRATCH / "module" / f"{TASK}_ignoresat") if ignore_sat else MOD
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    msp = 100.0 if ignore_sat else 1.0
    img_dir = TASKS
    rows, findings = [], {}

    def measure(name, n):
        f, (a, b, y0, y1) = (F8[name] if n == 5 else None) if False else (None, (0, 0, 0, 0))
        raise RuntimeError

    # Figure 8: 5 lanes
    dens8 = {}
    for name, (f, (a, b, y0, y1)) in F8.items():
        d, codes = _density(img_dir, f, a, b, y0, y1, 5, str(work / f"f8_{name}"), msp)
        dens8[name] = d
        for c in codes:
            findings.setdefault(c, 0)
            findings[c] += 1
    f8_ratios = {"F8 pCAD/CAD": dens8["pCAD"] / dens8["CAD"],
                 "F8 pS6K1/S6K1": dens8["pS6K1"] / dens8["S6K1"],
                 "F8 CAD/actin": dens8["CAD"] / dens8["actin"]}
    for rk, r in f8_ratios.items():
        rn = r / r[0]
        for i, (lab, v) in enumerate(zip(LANES8, rn)):
            rows.append({"figure": 8, "ratio": rk.split(" ", 1)[1], "lane_index": i + 1, "lane_label": lab,
                         "value": None if not np.isfinite(v) else float(v)})
    # Figure 9: 4 lanes
    for line, parts in F9.items():
        dd = {}
        for pn, (f, (a, b, y0, y1)) in parts.items():
            d, codes = _density(img_dir, f, a, b, y0, y1, 4, str(work / f"f9_{line}_{pn}"), msp)
            dd[pn] = d
            for c in codes:
                findings.setdefault(c, 0)
                findings[c] += 1
        r = dd["pCAD"] / dd["CAD"]
        rn = r / r[0]
        for i, (lab, v) in enumerate(zip(LANES9, rn)):
            rows.append({"figure": 9, "ratio": f"{line} pCAD/CAD", "lane_index": i + 1, "lane_label": lab,
                         "value": None if not np.isfinite(v) else float(v)})
    df = pd.DataFrame(rows)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "ratios.csv", index=False)
    (out / "findings.json").write_text(json.dumps(findings, indent=1))
    print(df.to_string())
    print("findings:", findings)
    score(out, label, extra_notes=f"module findings: {findings}")


def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def _canon_key(r):
    """("F8 pCAD/CAD" | "F9 NB26 pCAD/CAD" ...) from a row, whatever the spelling: figure 8 / Figure8 / Figure9_NB11,
    ratio pCAD/CAD / pCAD/totalCAD / phospho-CAD/total-CAD, totalCAD/beta-actin. The sheet does not fix the spelling,
    so the scorer normalizes it (lenient matching added after the first agent runs; module scores unchanged)."""
    import re as _re
    fig_s, rat = str(r.figure), str(r.ratio).lower().replace(" ", "")
    m = _re.search(r"[89]", fig_s)
    if not m:
        return None
    fig = m.group(0)
    if "actin" in rat:
        rk = "CAD/actin"
    elif "s6k" in rat:
        rk = "pS6K1/S6K1"
    elif "cad" in rat:
        rk = "pCAD/CAD"
    else:
        return None
    if fig == "8":
        return f"F8 {rk}"
    line = _re.search(r"NB\s*(26|11)", " ".join([fig_s, str(r.ratio), str(getattr(r, "lane_label", ""))]), _re.I)
    return f"F9 NB{line.group(1)} {rk}" if line else None


def score(run, label="module", extra_notes=""):
    df = _read(run, "ratios.csv")
    got = {}
    if df is not None and len(df):
        df.columns = [c.strip().lower() for c in df.columns]
        for r in df.itertuples():
            key = _canon_key(r)
            if key is None:
                continue
            v = pd.to_numeric(getattr(r, "value", None), errors="coerce")
            got[(key, int(float(r.lane_index)))] = None if pd.isna(v) else float(v)
    qs = []
    for rk, ref in REF.items():
        for i in range(1, len(ref)):  # lane 1 is 1.0 by construction, skip
            g = got.get((rk, i + 1))
            rel = None if (g is None or ref[i] == 0) else abs(g - ref[i]) / abs(ref[i])
            qs.append({"quantity": f"{rk} lane {i + 1}", "reference": ref[i], "got": g,
                       "rel_err": None if rel is None else round(rel, 4),
                       "ok": bool(rel is not None and rel <= TOL),
                       "source": "original Table S7 (ms cells-4533561 first submission; withdrawn, ERRATUM.md 1a)"})
    acc = sum(q["ok"] for q in qs) / len(qs) if df is not None else 0.0
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2026,
           "assay": "western blot: densitometry + loading-control normalization", "accuracy": round(acc, 4),
           "quantities": qs,
           "notes": ("Reference = the ORIGINAL Table S7 ratios, which the authors later withdrew as irreproducible "
                     "from the deposited images (ERRATUM.md). OK = within 25% of that value. " + extra_notes).strip()}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("task", "accuracy")}, indent=1))
    print("OK quantities:", sum(q["ok"] for q in qs), "/", len(qs))
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    sub.add_parser("build")
    m = sub.add_parser("module")
    m.add_argument("--ignore-sat", action="store_true")
    sp = sub.add_parser("score")
    sp.add_argument("run_dir")
    sp.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        module(a.ignore_sat)
    else:
        score(a.run_dir, a.label)


if __name__ == "__main__":
    main()
