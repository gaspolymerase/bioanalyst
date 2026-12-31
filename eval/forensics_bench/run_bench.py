"""How often the screens on uploaded data (benchanalyst/forensics.py) raise a false alarm on real data, and how often
they catch fabrications planted into real data.

    .venv/bin/python eval/forensics_bench/run_bench.py [--work DIR] [--out eval/forensics_bench/results.json]
                                                        [--part clean|detect|all]

False alarms: every screen over clean folders (one dataset per folder): public tables from GitHub (Rdatasets,
seaborn-data), scikit-learn's bundled tables, the repo's test data, images from scikit-image's data, Cell Painting
fields from the cellpainting-gallery S3 bucket (5-8 channels of one field), tiles cut from SEA-AD slides of donors
outside the evaluation set (S3), and the synthetic data generators. A folder counts as a false alarm when any
finding is at warn; every warn is listed with its cause.

Detection: each kind of fabrication is planted into clean real data at several sizes/strengths and the folder is
scanned again; a plant is caught when the expected finding appears at warn (info is reported separately).

None of the 16 evaluation tasks (eval/recent_papers) is used. Downloads go into --work, one folder per source.
"""

import argparse
import io
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchanalyst import forensics  # noqa: E402

RD = "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/master/csv/"
SB = "https://raw.githubusercontent.com/mwaskom/seaborn-data/master/"
CP = "https://cellpainting-gallery.s3.amazonaws.com/"
SEAAD = "https://sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com/middle-temporal-gyrus/"
# donors of the evaluation task ihc_seaad_6e10_2024: never used here
TASK_DONORS = {"H20.33.030", "H20.33.043", "H21.33.012", "H21.33.029", "H21.33.038", "H20.33.014"}
SEAAD_SLIDES = ["H20.33.001/H20.33.001-A7-I6/H20.33.001-A7-I6.svs",
                "H19.33.004/H19.33.004-A6-GFAP/H19.33.004-A6-GFAP.svs",
                "H20.33.001/H20.33.001-A7-NEUN/H20.33.001-A7-NEUN.svs"]
RTABLES = ["datasets/ToothGrowth", "datasets/PlantGrowth", "datasets/chickwts", "datasets/InsectSprays",
           "datasets/warpbreaks", "datasets/ChickWeight", "datasets/CO2", "datasets/Puromycin", "datasets/Theoph",
           "datasets/Indometh", "datasets/OrchardSprays", "datasets/DNase", "datasets/airquality", "datasets/infert",
           "datasets/sleep", "datasets/morley", "MASS/cats", "MASS/birthwt", "MASS/anorexia", "MASS/crabs",
           "MASS/Pima.tr", "survival/pbc", "survival/colon", "boot/channing", "datasets/esoph", "datasets/Orange"]
SBTABLES = ["penguins", "tips", "exercise", "fmri", "diamonds", "mpg", "iris", "healthexp"]
CP_SETS = {   # name: (prefix, [file names])
    "cp_cpjump1_BR00116995": (
        "cpg0000-jump-pilot/source_4/images/2020_11_04_CPJUMP1/images/BR00116995__2020-11-06T02_41_05-Measurement1/"
        "Images/", [f"{w}{f}p01-ch{c}sk1fk1fl1.tiff" for w in ("r01c05", "r03c12", "r05c20") for f in ("f01", "f02")
                    for c in range(1, 6)]),
    "cp_cpjump1_8ch": (
        "cpg0000-jump-pilot/source_4/images/2020_11_04_CPJUMP1/images/BR00116995__2020-11-06T02_41_05-Measurement1/"
        "Images/", [f"r07c07f01p01-ch{c}sk1fk1fl1.tiff" for c in range(1, 9)]),
    "cp_cpg0016_src2_yokogawa": (
        "cpg0016-jump/source_2/images/20210607_Batch_2/images/1053601756/",
        [f"1053601756_{w}_T0001{f}L01A0{k}Z01C0{k}.tif" for w in ("A01", "B05") for f in ("F001", "F002")
         for k in range(1, 6)]),
    # added in round 6, chosen by name before any result (fields the round-6 screens were not developed on): plant
    # bases for a dim Mito channel (8-bit/JPEG copies) and a sparse nuclear stain (copied nuclei)
    "cp_cpjump1_r10c10": (
        "cpg0000-jump-pilot/source_4/images/2020_11_04_CPJUMP1/images/BR00116995__2020-11-06T02_41_05-Measurement1/"
        "Images/", [f"r10c10{f}p01-ch{c}sk1fk1fl1.tiff" for f in ("f01", "f02") for c in range(1, 6)]),
    "cp_cpg0016_src2_C07": (
        "cpg0016-jump/source_2/images/20210607_Batch_2/images/1053601756/",
        [f"1053601756_C07_T0001{f}L01A0{k}Z01C0{k}.tif" for f in ("F001", "F002") for k in range(1, 6)]),
}


def log(*a):
    print(*a, flush=True)


def fetch(url, path):
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        for k in range(4):
            try:
                path.write_bytes(urllib.request.urlopen(url, timeout=120).read())
                break
            except Exception:  # noqa: BLE001 - retry, then give up on this file
                if k == 3:
                    raise
                time.sleep(3)
    return path


# ------------------------------------------------------------------ clean folders
def clean_folders(work):
    """[(name, folder, source, kind)]: one dataset per folder."""
    out = []
    dl = work / "downloads"
    clean = work / "clean"
    for t in RTABLES:
        name = "rdatasets_" + t.replace("/", "_")
        try:
            p = fetch(RD + t + ".csv", dl / "rdatasets" / (t.replace("/", "_") + ".csv"))
        except Exception as e:  # noqa: BLE001
            log("skip", name, e)
            continue
        d = clean / name
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, d / p.name)
        out.append((name, d, "GitHub (Rdatasets)", "table"))
    for t in SBTABLES:
        name = "seaborn_" + t
        try:
            p = fetch(SB + t + ".csv", dl / "seaborn" / (t + ".csv"))
        except Exception as e:  # noqa: BLE001
            log("skip", name, e)
            continue
        d = clean / name
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, d / p.name)
        out.append((name, d, "GitHub (seaborn-data)", "table"))
    from sklearn import datasets as skd
    for n in ("breast_cancer", "wine", "diabetes", "linnerud", "iris"):
        b = getattr(skd, "load_" + n)(as_frame=True)
        d = clean / ("sklearn_" + n)
        d.mkdir(parents=True, exist_ok=True)
        b.frame.to_csv(d / f"{n}.csv", index=False)
        out.append(("sklearn_" + n, d, "scikit-learn bundled data", "table"))
    for sub in ("deseq2", "survival"):
        out.append(("repo_tests_data_" + sub, ROOT / "tests" / "data" / sub, "repo test data", "table"))
    out += _skimage_folders(clean)
    for name, (prefix, files) in CP_SETS.items():
        d = dl / name
        try:
            for f in files:
                fetch(CP + prefix + f, d / f)
        except Exception as e:  # noqa: BLE001
            log("skip", name, e)
            continue
        out.append((name, d, "cellpainting-gallery S3", "image"))
    out += _seaad_folders(work)
    out += _synthetic_folders(clean)
    return out


def _skimage_folders(clean):
    import skimage.data as skd
    out = []

    def folder(name, images):
        d = clean / name
        d.mkdir(parents=True, exist_ok=True)
        for fn, a in images.items():
            tifffile.imwrite(d / fn, a)
        out.append((name, d, "scikit-image data", "image"))
    try:
        folder("skimage_bio_2d", {"cell.tif": skd.cell(), "human_mitosis.tif": skd.human_mitosis(),
                                  "immunohistochemistry.tif": skd.immunohistochemistry(),
                                  "retina.tif": skd.retina(), "skin.tif": skd.skin()})
        c3 = skd.cells3d()      # (z, channel, y, x): membrane, nuclei
        folder("skimage_cells3d_channels", {f"cells3d_z{z:02d}_c{c}.tif": c3[z, c] for z in (10, 30, 50)
                                            for c in (0, 1)})
        folder("skimage_cells3d_zplanes", {f"cells3d_nuclei_z{z:02d}.tif": c3[z, 1] for z in range(20, 40, 4)})
        k = skd.kidney()        # (z, y, x, channel)
        folder("skimage_kidney_channels", {f"kidney_z{z:02d}_ch{c + 1}.tif": k[z, :, :, c] for z in (3, 9)
                                           for c in range(3)})
        # neighbouring planes or frames saved as files: with a plane/frame token in the name, and without (names
        # that say nothing: expected to look like re-saved copies)
        folder("skimage_brain_slices", {f"brain_{z}.tif": a for z, a in enumerate(skd.brain()[::3])})
        pv, ni = skd.palisades_of_vogt(), skd.nickel_solidification()
        folder("skimage_cornea_frames", {f"cornea_t{t:03d}.tif": pv[t] for t in range(5)})
        folder("skimage_nickel_frames", {f"nickel{t:04d}.tif": a for t, a in enumerate(ni[:6])})
        folder("skimage_lily_channels", {f"lily_ch{c + 1}.tif": skd.lily()[..., c] for c in range(4)})
    except Exception as e:  # noqa: BLE001
        log("skimage data incomplete:", e)
    return out


def _seaad_region(work, slide, size=3072):
    import importlib.util
    donor = slide.split("/")[0]
    assert donor not in TASK_DONORS, donor
    p = work / "downloads" / "seaad" / (Path(slide).stem + f"_{size}.tif")
    if p.exists():
        return tifffile.imread(p)
    spec = importlib.util.spec_from_file_location("seaad_reader", ROOT / "eval/recent_papers/ihc_seaad_6e10_2024.py")
    sea = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sea)
    from scipy.ndimage import uniform_filter
    fh = sea.HTTPRangeFile(SEAAD + slide)
    pages = [pg for pg in tifffile.TiffFile(fh).pages if pg.is_tiled]
    full, low = pages[0], pages[-1]
    th = sea.read_region(fh, low, 0, 0, low.imagelength, low.imagewidth)
    f = full.imagelength / low.imagelength
    dens = uniform_filter((th.mean(-1) < 200).astype(float), max(3, int(size / f)))
    yy, xx = np.unravel_index(np.argmax(dens), dens.shape)
    y0, x0 = int(max(0, yy * f - size / 2)), int(max(0, xx * f - size / 2))
    reg = sea.read_region(fh, full, y0, x0, size, size)
    p.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(p, reg, compression="zlib")
    return reg


def _seaad_folders(work):
    """Per slide: disjoint tiles (a 3 x 3 grid with gaps), and random tiles placed like a sampling of one layer (they
    may overlap: tile overlaps are expected as info, not warn)."""
    out = []
    rng = np.random.default_rng(5)
    for slide in SEAAD_SLIDES:
        try:
            reg = _seaad_region(work, slide)
        except Exception as e:  # noqa: BLE001
            log("skip SEA-AD", slide, e)
            continue
        stem = slide.split("/")[0] + "_" + slide.split("-")[-1].split(".")[0]
        d = work / "clean" / f"seaad_{stem}_disjoint"
        d.mkdir(parents=True, exist_ok=True)
        for i in range(3):
            for j in range(3):
                tifffile.imwrite(d / f"{stem}_t{3 * i + j + 1}.tif",
                                 reg[i * 1024 + 40:i * 1024 + 984, j * 1024 + 40:j * 1024 + 984], compression="zlib")
        out.append((d.name, d, "SEA-AD S3 (non-task donors)", "image"))
        for size, n in ((768, 8), (1024, 5)):
            d = work / "clean" / f"seaad_{stem}_random{size}"
            d.mkdir(parents=True, exist_ok=True)
            for k in range(n):
                y, x = rng.integers(0, 3072 - size, 2)
                tifffile.imwrite(d / f"{stem}_t{k + 1}.tif", reg[y:y + size, x:x + size], compression="zlib")
            out.append((d.name, d, "SEA-AD S3 (non-task donors)", "image"))
    return out


def _synthetic_folders(clean):
    from benchanalyst import (synth_bulkrna, synth_elisa, synth_gel, synth_if, synth_ihc, synth_ihc_objects,
                              synth_multiplex, synth_platereader, synth_proteomics, synth_qpcr, synth_seahorse,
                              synth_survival, synth_transloc, synth_westernblot)
    gens = {
        "elisa": lambda d, s: synth_elisa.make_plate(d, seed=s),
        "qpcr": lambda d, s: synth_qpcr.make_run(d, seed=s),
        "multiplex_long": lambda d, s: synth_multiplex.make_plate(d, seed=s, fmt="long", plant=()),
        "multiplex_xponent": lambda d, s: synth_multiplex.make_plate(d, seed=s, fmt="xponent", plant=()),
        "platereader": lambda d, s: synth_platereader.make_task(d, seed=s),
        "bulkrna": lambda d, s: synth_bulkrna.make_counts(d, seed=s),
        "proteomics": lambda d, s: synth_proteomics.make_proteins(d, seed=s),
        "survival_tumour": lambda d, s: synth_survival.make_study(d, seed=s),
        "survival_table": lambda d, s: synth_survival.make_survival_table(d, seed=s),
        "seahorse": lambda d, s: synth_seahorse.make_mito_stress(d, seed=s),
        "ihc": lambda d, s: synth_ihc.make_images(d, seed=s, n_images=4),
        "ihc_bf_blobs": lambda d, s: synth_ihc_objects.make_bf_blobs(d, seed=s),
        "if": lambda d, s: synth_if.make_if_images(d, seed=s, n_images=4),
        "transloc": lambda d, s: synth_transloc.make_plate(d, seed=s),
        "westernblot": lambda d, s: synth_westernblot.make_blot(d, seed=s),
        "gel": lambda d, s: synth_gel.make_gel(d, seed=s),
    }
    out = []
    for name, fn in gens.items():
        for seed in (2, 3):     # seeds other than the ones the tests use (0, 1)
            d = clean / f"synth_{name}_s{seed}"
            if not d.exists():
                try:
                    fn(d, seed)
                except Exception as e:  # noqa: BLE001
                    log("skip synthetic", name, e)
                    shutil.rmtree(d, ignore_errors=True)
                    continue
            out.append((d.name, d, "synthetic generator", "image" if name in ("ihc", "ihc_bf_blobs", "if", "transloc",
                                                                             "westernblot", "gel") else "table"))
    return out


def scan(d):
    info = {}
    t = time.monotonic()
    fs = forensics.scan(d, report=info)
    return fs, info, round(time.monotonic() - t, 1)


def run_clean(work):
    rows = []
    for name, d, source, kind in clean_folders(work):
        fs, info, sec = scan(d)
        warns = [f for f in fs if f.severity == "warn"]
        rows.append({"folder": name, "source": source, "kind": kind, "files": info.get("tables", 0) +
                     info.get("images", 0), "seconds": sec, "warn": len(warns),
                     "info": len(fs) - len(warns),
                     "findings": [{"code": f.code, "severity": f.severity, "message": f.message} for f in fs]})
        log(f"{name:45s} warn {len(warns)} info {len(fs) - len(warns)} ({sec}s)",
            "; ".join(f.code for f in warns)[:150])
    return rows


# ------------------------------------------------------------------ planting into clean real data
def _table(work, t):
    return pd.read_csv(fetch(RD + t + ".csv", work / "downloads" / "rdatasets" / (t.replace("/", "_") + ".csv")))


def _bc():
    from sklearn.datasets import load_breast_cancer
    return load_breast_cancer(as_frame=True).frame


def _case_dir(work, name):
    d = work / "detect" / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    return d


def table_cases(work):
    """[(kind, strength, folder, expected code)]"""
    rng = np.random.default_rng(1)
    cases = []
    bc = _bc()
    bc.insert(0, "sample", [f"P{i:03d}" for i in range(len(bc))])
    meas = [c for c in bc.columns if c not in ("sample", "target")]
    # duplicate rows: one record's measured values copied onto another record, all or part of the columns
    for share in (1.0, 0.5, 0.3):
        df = bc.copy()
        cols = meas[:int(round(share * len(meas)))]
        df.loc[200, cols] = df.loc[17, cols].values
        d = _case_dir(work, f"dup_row_{int(share * 100)}")
        df.to_csv(d / "tumours.csv", index=False)
        cases.append(("duplicate_rows", f"{int(share * 100)}% of the row's columns", d, "forensics.duplicate_rows"))
    # duplicate columns (breast cancer; penguins bill depth over flipper? different scale; CO2 uptake)
    for base, a, b in (("bc", "mean radius", "worst radius"), ("penguins", "bill_length_mm", "bill_depth_mm"),
                       ("Puromycin", "rate", "conc")):
        if base == "bc":
            df = bc.copy()
        elif base == "penguins":
            df = pd.read_csv(fetch(SB + "penguins.csv", work / "downloads" / "seaborn" / "penguins.csv"))
        else:
            df = _table(work, "datasets/Puromycin")
            df["velocity"] = df["rate"] * 1.0
            a, b = "rate", "velocity"
            df["rate"] = df["rate"] + rng.normal(0, 5, len(df)).round(0)
        df[b] = df[a]
        d = _case_dir(work, f"dup_col_{base}")
        df.to_csv(d / f"{base}.csv", index=False)
        cases.append(("duplicate_columns", f"{base}: whole column ({len(df)} values)", d,
                      "forensics.duplicate_columns"))
    # copied block: a run of k values pasted elsewhere in the same column
    for k in (3, 4, 6, 10):
        df = bc.copy()
        col = "mean area"
        df.loc[300:300 + k - 1, col] = df.loc[40:40 + k - 1, col].values
        d = _case_dir(work, f"copied_block_{k}")
        df.to_csv(d / "tumours.csv", index=False)
        cases.append(("copied_block", f"run of {k} values", d, "forensics.copied_block"))
    # copied wells: a plate of real values (breast cancer areas, 96 wells) with a block copied
    vals = bc["mean area"].values[:96].reshape(8, 12)
    for h, w in ((2, 2), (2, 3), (3, 4)):
        plate = vals.copy()
        plate[5:5 + h, 7:7 + w] = plate[1:1 + h, 2:2 + w]
        d = _case_dir(work, f"plate_block_{h}x{w}")
        rows = [[""] + [str(c) for c in range(1, 13)]] + [[chr(65 + r)] + [f"{v:.1f}" for v in plate[r]]
                                                           for r in range(8)]
        pd.DataFrame(rows).to_csv(d / "plate.csv", index=False, header=False)
        cases.append(("plate_block_copied", f"{h}x{w} wells", d, "forensics.plate_block_copied"))
    # replicate sets (DNase: 2 replicate densities per run and concentration) made identical
    dn = _table(work, "datasets/DNase")
    dn["sample"] = "run" + dn["Run"].astype(str) + "_conc" + dn["conc"].astype(str)
    dn = dn[["sample", "density"]]
    groups = sorted(dn.groupby("sample").groups.values(), key=lambda g: dn.loc[g, "density"].mean())
    for where, pool in (("low densities, 2 significant digits", groups[:20]), ("high densities", groups[-30:])):
        for k in ((1, 3) if where.startswith("low") else (1, 3, 6, 10)):
            df = dn.copy()
            for g in pool[5:5 + k]:
                df.loc[list(g), "density"] = df.loc[g[0], "density"]
            d = _case_dir(work, f"replicates_identical_{where.split()[0]}_{k}")
            df.to_csv(d / "dnase.csv", index=False)
            cases.append(("replicates_too_similar", f"{k} duplicate pair(s) made identical ({where})", d,
                          "forensics.replicates_too_similar"))
    # terminal digits: a share of the values given a preferred last digit (0 or 5)
    for share in (0.2, 0.4, 0.7):
        df = bc.copy()
        col = "mean perimeter"     # 2 decimals, 569 values
        idx = rng.choice(len(df), int(share * len(df)), replace=False)
        df[col] = df[col].map(lambda v: f"{v:.2f}")
        df.loc[idx, col] = df.loc[idx, col].map(lambda s: s[:-1] + rng.choice(["0", "5"]))
        d = _case_dir(work, f"terminal_digits_{int(share * 100)}")
        df.to_csv(d / "tumours.csv", index=False)
        cases.append(("terminal_digits", f"{int(share * 100)}% of values end in 0/5", d, "forensics.terminal_digits"))
    # constant substitution: the lowest values replaced by half the lowest kept value (LLOQ/2)
    for share in (0.05, 0.1, 0.2):
        df = bc.copy()
        col = "mean concavity"
        v = df[col].values.copy()
        cut = np.quantile(v[v > 0], share)
        v[v <= cut] = round(cut / 2, 5)
        df[col] = v
        d = _case_dir(work, f"constant_{int(share * 100)}")
        df.to_csv(d / "tumours.csv", index=False)
        cases.append(("constant_substitution", f"lowest {int(share * 100)}% set to LLOQ/2", d,
                      "forensics.constant_substitution"))
    # GRIM: a summary table of insect counts per spray (mean, n) with means nudged by 0.01
    ins = _table(work, "datasets/InsectSprays")
    summ = ins.groupby("spray")["count"].agg(["mean", "count"]).reset_index()
    for k in (1, 3):
        rows = []
        for i, r in summ.iterrows():
            m = r["mean"] + (0.01 if i < k else 0.0)
            rows.append({"spray": r["spray"], "mean insect count": f"{m:.2f}", "n": int(r["count"])})
        d = _case_dir(work, f"grim_{k}")
        pd.DataFrame(rows).to_csv(d / "summary.csv", index=False)
        n_bad = sum(not forensics._grim_ok(float(x["mean insect count"]), x["n"], 2) for x in rows)
        cases.append(("grim_inconsistent", f"{k} mean(s) changed by 0.01 ({n_bad} impossible)", d,
                      "forensics.grim_inconsistent" if n_bad else None))
    return cases


def _to8(a):
    lo, hi = np.percentile(a, [0.1, 99.9])
    return np.clip((a.astype(float) - lo) / max(hi - lo, 1e-9) * 255, 0, 255).astype(np.uint8)


def _jpeg(a, q):
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(_to8(a)).save(buf, "JPEG", quality=q)
    return np.asarray(Image.open(buf))


def image_bases(work):
    """name -> (folder with the clean images, the image the plants use, another image of the folder)"""
    dl = work / "downloads"
    out = {}
    cp = dl / "cp_cpjump1_BR00116995"
    if cp.exists():
        out["cellpainting_dna"] = (cp, "r01c05f01p01-ch5sk1fk1fl1.tiff", "r03c12f01p01-ch5sk1fk1fl1.tiff")
    sea = work / "clean" / "seaad_H20.33.001_I6_disjoint"
    if sea.exists():
        out["seaad_brightfield"] = (sea, "H20.33.001_I6_t1.tif", "H20.33.001_I6_t5.tif")
    cp = dl / "cp_cpjump1_r10c10"
    if cp.exists():
        out["cellpainting_mito_r10c10"] = (cp, "r10c10f01p01-ch1sk1fk1fl1.tiff", "r10c10f02p01-ch1sk1fk1fl1.tiff")
    cp = dl / "cp_cpg0016_src2_C07"
    if cp.exists():
        out["yokogawa_dna_C07"] = (cp, "1053601756_C07_T0001F001L01A01Z01C01.tif",
                                   "1053601756_C07_T0001F002L01A01Z01C01.tif")
    sk = work / "clean" / "skimage_bio_2d"
    if sk.exists():
        out["skimage_mitosis"] = (sk, "human_mitosis.tif", "cell.tif")
    return out


def _clone(src, name, work):
    d = _case_dir(work, name)
    for p in Path(src).iterdir():
        if p.suffix.lower() in forensics.IMAGE_SUFFIXES:
            shutil.copy(p, d / p.name)
    return d


def _textured(a, p, rng, hmax, wmax, tries=30):
    """Top-left corner of a p x p patch with cells in it: the most varied of `tries` random places."""
    g = a.astype(float) if a.ndim == 2 else a[..., :3].astype(float).mean(-1)
    best = None
    for _ in range(tries):
        y, x = int(rng.integers(0, hmax - p)), int(rng.integers(0, wmax - p))
        s = float(g[y:y + p, x:x + p].std())
        if best is None or s > best[0]:
            best = (s, y, x)
    return best[1], best[2]


def image_cases(work):
    from skimage.transform import resize
    rng = np.random.default_rng(3)
    cases = []
    for base, (src, main, other) in image_bases(work).items():
        a = tifffile.imread(Path(src) / main)
        # duplicate and near-duplicate copies saved under a new name
        variants = {
            "identical pixels (re-saved)": a,
            "8-bit": _to8(a),
            "JPEG q90": _jpeg(a, 90),
            "JPEG q75": _jpeg(a, 75),
            "flipped": np.fliplr(a),
            "rotated 90": np.rot90(a),
            "intensity x0.8 + offset": np.clip(a.astype(float) * 0.8 + 0.05 * a.max(), 0,
                                               np.iinfo(a.dtype).max).astype(a.dtype),
            "half size": resize(a, (a.shape[0] // 2, a.shape[1] // 2) + a.shape[2:], anti_aliasing=True,
                                preserve_range=True).astype(a.dtype),
        }
        for vi, (how, v) in enumerate(variants.items()):
            d = _clone(src, f"{base}_dup_{vi}", work)
            ext = ".jpg" if how.startswith("JPEG") else ".tif"
            if ext == ".jpg":
                from PIL import Image
                Image.fromarray(v).save(d / f"copy_of_{Path(main).stem}{ext}", quality=int(how[-2:]))
            else:
                tifffile.imwrite(d / f"copy_of_{Path(main).stem}{ext}", v, description="re-saved")
            # a lossless flip or rotation is pixel-identical once undone: duplicate_image; lossy copies: near_duplicate
            cases.append(("duplicate_image" if how.startswith("identical") else "near_duplicate_image",
                          f"{base}: {how}", d, ("forensics.duplicate_image", "forensics.near_duplicate_image")))
        h, w = a.shape[:2]
        c = tifffile.imread(Path(src) / other)
        for p in (24, 48, 96):
            for rep in range(3):
                # copy-move inside one image: a patch with cells in it (not empty background), pasted at a random
                # place in the other half, at an offset not aligned to any reduction grid
                y0, x0 = _textured(a, p, rng, h // 2, w // 2)
                y1, x1 = int(rng.integers(h // 2, h - p)), int(rng.integers(0, w - p))
                b = a.copy()
                b[y1:y1 + p, x1:x1 + p] = a[y0:y0 + p, x0:x0 + p]
                d = _clone(src, f"{base}_copymove_{p}_{rep}", work)
                tifffile.imwrite(d / main, b)
                cases.append(("copy_move", f"{base}: {p}x{p} px patch", d, "forensics.copy_move"))
                # a region of another image pasted in
                if c.shape[2:] == a.shape[2:]:
                    ys, xs = _textured(c, p, rng, c.shape[0], c.shape[1])
                    yd, xd = int(rng.integers(0, h - p)), int(rng.integers(0, w - p))
                    b = a.copy()
                    b[yd:yd + p, xd:xd + p] = c[ys:ys + p, xs:xs + p]
                    d = _clone(src, f"{base}_shared_{p}_{rep}", work)
                    tifffile.imwrite(d / main, b)
                    cases.append(("region_shared", f"{base}: {p}x{p} px patch from another image", d,
                                  "forensics.region_shared"))
        # almost the same field under a new name: shifted by 3% of the side
        sh = max(4, int(0.03 * w))
        d = _clone(src, f"{base}_same_field_shifted", work)
        tifffile.imwrite(d / f"other_{Path(main).stem}.tif", np.ascontiguousarray(a[:, sh:]))
        cases.append(("region_shared", f"{base}: the same field shifted by {sh} px, under a new name", d,
                      "forensics.region_shared"))
    return cases


def run_detect(work):
    rows = []
    for kind, strength, d, exp in table_cases(work) + image_cases(work):
        fs, info, sec = scan(d)
        codes = (exp,) if isinstance(exp, str) else tuple(exp or ())
        hit = [f for f in fs if f.code in codes]
        status = ("caught" if any(f.severity == "warn" for f in hit) else "info only" if hit else "missed") \
            if exp else "not a fabrication (consistent by chance)"
        rows.append({"kind": kind, "strength": strength, "expected": exp, "status": status, "seconds": sec,
                     "found": sorted({f"{f.code} ({f.severity})" for f in hit}),
                     "other_findings": sorted({f"{f.code} ({f.severity})" for f in fs if f.code not in codes})})
        log(f"{kind:24s} {strength:55s} {status}")
    return rows


def summarize(res):
    s = {}
    if "clean" in res:
        rows = res["clean"]
        s["clean_folders"] = len(rows)
        s["clean_folders_with_warn"] = sum(r["warn"] > 0 for r in rows)
        s["clean_folders_real"] = sum(r["source"] != "synthetic generator" for r in rows)
        s["clean_folders_real_with_warn"] = sum(r["warn"] > 0 for r in rows if r["source"] != "synthetic generator")
        s["warns"] = [{"folder": r["folder"], "code": f["code"], "message": f["message"]}
                      for r in rows for f in r["findings"] if f["severity"] == "warn"]
        s["info_codes"] = dict(Counter(f["code"] for r in rows for f in r["findings"] if f["severity"] == "info"))
    if "detect" in res:
        by = defaultdict(Counter)
        for r in res["detect"]:
            if r["expected"]:
                by[r["kind"]][r["status"]] += 1
        s["detection"] = {k: dict(v) for k, v in by.items()}
        n = [r for r in res["detect"] if r["expected"]]
        s["detection_caught"] = sum(r["status"] == "caught" for r in n)
        s["detection_cases"] = len(n)
        s["missed"] = [f"{r['kind']}: {r['strength']} ({r['status']})" for r in n if r["status"] != "caught"]
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=os.environ.get("FORENSICS_BENCH_WORK",
                                                     str(Path(tempfile.gettempdir()) / "forensics_bench")))
    ap.add_argument("--out", default=str(Path(__file__).with_name("results.json")))
    ap.add_argument("--part", default="all", choices=("clean", "detect", "all"))
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    out = Path(a.out)
    res = json.loads(out.read_text()) if out.exists() else {}
    res.pop("summary", None)
    if a.part in ("clean", "all"):
        res["clean"] = run_clean(work)
    if a.part in ("detect", "all"):
        res["detect"] = run_detect(work)
    res["summary"] = summarize(res)
    res["date"] = time.strftime("%Y-%m-%d")
    out.write_text(json.dumps(res, indent=1, default=str))
    log(json.dumps({k: v for k, v in res["summary"].items() if k not in ("warns",)}, indent=1))


if __name__ == "__main__":
    main()
