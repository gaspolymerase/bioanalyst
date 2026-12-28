"""Brightfield IHC, DAB-positive object density (benchanalyst/assays/ihc.py brightfield path + ihc_objects
count_objects) on a recent paper's whole-slide images, scored against the authors' published HALO quantification.

Paper    Gabitto MI, Travaglini KJ, Rachleff VM, ... Lein ES, Miller JA. "Integrated multimodal cell atlas of
         Alzheimer's disease." Nature Neuroscience 27, 2366-2383 (2024). DOI 10.1038/s41593-024-01774-5. (SEA-AD)
Data     SEA-AD quantitative neuropathology, public S3 bucket sea-ad-quantitative-neuropathology (us-west-2; Allen
         Institute terms of use, free for research with attribution): middle-temporal-gyrus/<donor>/<donor>-*-I6/
         <slide>.svs (Aperio ScanScope, 20x, ~0.50 um/px, JPEG tiles) and <slide>.annotations (HALO layer
         polygons). The I6 slides are a duplex: 6e10 (amyloid beta / APP) in DAB brown, Iba1 (microglia) in a blue
         chromogen, light hematoxylin counterstain.
         Reference table: full-tabular-data/MTG_all-values_aibs-ids_20250922.csv (SEA-AD release of 2025-09-22),
         columns "number of 6e10 positive objects per area" (per um^2) and "average 6e10 positive object area"
         (um^2), per donor and analysis region (Layer1, Layer2, Layer3, Layer4, Layer5-6, Grey matter).
         This is a different stain from the NeuN tasks used earlier in the project (round 1/2 SEA-AD NeuN).
Subset   6 donors with an MTG I6 slide, picked by a fixed rule before any image was looked at: sort the donors with an
         I6 slide by their grey-matter 6e10 object density and take the donors at ranks round(linspace(0, n-1, 6)),
         so that the set spans the range from (near) no plaques to the most. Per donor and layer (Layer1, Layer2,
         Layer3, Layer5-6; Layer4 is skipped) random tiles at full resolution whose 5 x 5 grid points lie >= 95% inside
         the layer polygon (seed 0): 2 tiles of 1536 x 1536 px, or, where the layer is too thin for that (Layers 1-2),
         the same area in smaller tiles (1024, 768 or 512 px; e.g. 5 x 1024 or 8 x 768), read from the SVS over HTTP
         range requests (tiles decoded with Pillow). RGB TIFFs (zlib), pixel size in the resolution tags.

What is compared: per donor x layer (24 values) the 6e10 (DAB) object density in objects/mm^2 (the analysis pools
its two tiles of the layer) vs HALO; also per donor the density pooled over the 4 layers (8 tiles) vs HALO's
"Grey matter" value, Spearman rho across the 6 donors, and the median object area vs HALO's average object area.
Accuracy = 1 - median relative error of the 20 donor x layer densities (5 donors x 4 layers; see EXCLUDED), clipped to [0, 1] (the same form as the
SEA-AD NeuN accuracy in eval/QWEN4-MATRIX.md). A layer missing from the output counts as relative error 1.
Caveat: the tiles cover ~4.7 mm^2 of each slide, HALO measured the whole layer; with tens of plaques per mm^2 the
sampling error alone is ~10-30% per layer (reported).

Parameters, fixed before the module run (module defaults from synthetic DAB blobs and SEA-AD NeuN):
  load(modality='brightfield', pixel size from the TIFF tags), qc(), count_objects(channel='dab', method='threshold',
  threshold='auto') with every other default (object diameter estimated per image, default size limits), i.e. what
  an analyst gets for "count the DAB plaques". Per layer: sum of objects / sum of analysed tissue area of its tiles
  (the module's own area; whole tile if it reports none).
  Since 2026-12-28 (fix of eval/RECENT-PAPERS-EVAL.md finding C11) the module arm uses the options the sheet itself
  names, now that the module has them: object_type='plaque' (the sheet asks for "amyloid plaques and other 6e10+
  deposits": the module's preset for 15-50 um deposits, batch/background-referenced threshold that can return zero),
  second_chromogen='blue' (the sheet: Iba1 "in a blue chromogen"), within='tissue' (the sheet: "objects / tissue
  area"). No size or threshold was taken from the HALO table; the preset's values are the module defaults.
  The run before the fix (per-image Otsu, estimated diameter) scored 0.00.

Usage:  .venv/bin/python eval/recent_papers/ihc_seaad_6e10_2024.py fetch|build|module|score RUN_DIR [--label NAME]
"""

import io
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "ihc_seaad_6e10_2024"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
BUCKET = "https://sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com/"
TABLE = "full-tabular-data/MTG_all-values_aibs-ids_20250922.csv"
LAYERS = ["Layer1", "Layer2", "Layer3", "Layer5-6"]
TILE, PER_LAYER, N_DONORS, SEED = 1536, 2, 6, 0
SIZES = (1536, 1024, 768, 512)
# found after the first module run (its glass tiles gave ~0 objects): the slide's HALO layer polygons do not align with
# the I6 scan (drawn on the thumbnail they cover a small area partly off the tissue; Layer1 and Layer5-6 tiles are
# glass). A data problem, not a module one: the donor is left out of the task and the reference (5 donors remain).
EXCLUDED = {"H20.33.014": "HALO annotation polygons do not align with the I6 scan (tiles fall on glass)"}
COL_D = "number of 6e10 positive objects per area"
COL_A = "average 6e10 positive object area"
PAPER = ("Gabitto MI et al. Integrated multimodal cell atlas of Alzheimer's disease. Nature Neuroscience 27, "
         "2366-2383 (2024)")
DOI = "10.1038/s41593-024-01774-5"

SHEET = """# Brightfield IHC analysis task (amyloid plaques, human cortex)

Brightfield tiles from immunohistochemistry slides of human middle temporal gyrus (post-mortem, aged donors), one
slide per donor. Each slide is a duplex stain: **6e10 (amyloid beta) in DAB (brown)** and Iba1 (microglia) in a
**blue** chromogen, with a light hematoxylin counterstain. Scanned on an Aperio ScanScope at 20x (about 0.50 um per
pixel; the exact value is in each TIFF's resolution tags). Tiles are 1536 x 1536 px (smaller, and more of them, in
thin layers), sampled at random inside cortical layers that a pathologist outlined. File names: `<donor>_<layer>_t<k>.tif`, layer one of Layer1, Layer2,
Layer3, Layer5-6.

Count the 6e10-positive (DAB) objects (amyloid plaques and other 6e10+ deposits) in each tile and measure their
sizes. Report the density per layer for each donor (pool a layer's tiles: objects / tissue area), and for each donor
over all its tiles.

Write `layers.csv` with columns `donor,layer,objects,tissue_mm2,objects_per_mm2,median_object_area_um2` (one row per
donor and layer) and `donors.csv` with columns `donor,objects_per_mm2` (all tiles of the donor pooled), and explain how
the DAB was separated from the blue chromogen and the counterstain, what size of object you counted, and any image
problems.
"""


class HTTPRangeFile(io.RawIOBase):
    def __init__(self, url, block=1 << 18, max_blocks=512):
        import requests
        self.url, self.s, self.pos, self.block, self.max_blocks, self.cache = url, requests.Session(), 0, block, max_blocks, {}
        r = self.s.head(url, allow_redirects=True)
        r.raise_for_status()
        self.size = int(r.headers["Content-Length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off)
        return self.pos

    def _blk(self, i):
        if i not in self.cache:
            a = i * self.block
            b = min(self.size, a + self.block) - 1
            for k in range(5):
                try:
                    r = self.s.get(self.url, headers={"Range": f"bytes={a}-{b}"}, timeout=120)
                    r.raise_for_status()
                    break
                except Exception:
                    if k == 4:
                        raise
                    time.sleep(2 + 3 * k)
            self.cache[i] = r.content
            if len(self.cache) > self.max_blocks:
                self.cache.pop(next(iter(self.cache)))
        return self.cache[i]

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        out = bytearray()
        while n > 0:
            i = self.pos // self.block
            o = self.pos - i * self.block
            b = self._blk(i)[o:o + n]
            out += b
            self.pos += len(b)
            n -= len(b)
        return bytes(out)

    def readinto(self, b):
        d = self.read(len(b))
        b[:len(d)] = d
        return len(d)


def _decode_tile(fh, page, idx):
    """one Aperio 'JPEG/RGB' tile: JPEGTables + tile data, decoded by Pillow as RGB (no YCbCr transform)"""
    from PIL import Image
    fh.seek(page.dataoffsets[idx])
    data = fh.read(page.databytecounts[idx])
    t = page.jpegtables
    if t is not None and len(t) > 4:
        data = t[:-2] + data[2:]
    im = Image.open(io.BytesIO(data))
    if page.photometric == 2:            # RGB photometric: components are stored as RGB
        im.tile = [(x[0], x[1], x[2], ("RGB", "RGB")) for x in im.tile]
    return np.asarray(im.convert("RGB"))


def read_region(fh, page, y0, x0, h, w):
    th, tw = page.tilelength, page.tilewidth
    nx = -(-page.imagewidth // tw)
    out = np.zeros((h, w, 3), np.uint8)
    for ty in range(y0 // th, (y0 + h - 1) // th + 1):
        for tx in range(x0 // tw, (x0 + w - 1) // tw + 1):
            t = _decode_tile(fh, page, ty * nx + tx)
            ys, xs = ty * th, tx * tw
            a0, a1 = max(y0, ys), min(y0 + h, ys + th)
            b0, b1 = max(x0, xs), min(x0 + w, xs + tw)
            out[a0 - y0:a1 - y0, b0 - x0:b1 - x0] = t[a0 - ys:a1 - ys, b0 - xs:b1 - xs]
    return out


def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    try:
        return pd.read_csv(p)
    except Exception:
        return None


def _col(df, *names):
    low = {c.lower().strip(): c for c in df.columns}
    for n in names:
        if n in low:
            return low[n]
    return None


def _ls(prefix, delimiter=True):
    keys, prefs, tok = [], [], None
    while True:
        u = (BUCKET + "?list-type=2&prefix=" + urllib.parse.quote(prefix) + ("&delimiter=/" if delimiter else "")
             + ("&continuation-token=" + urllib.parse.quote(tok) if tok else ""))
        s = urllib.request.urlopen(u, timeout=120).read().decode()
        keys += re.findall(r"<Key>([^<]*)</Key>", s)
        prefs += re.findall(r"<Prefix>([^<]*)</Prefix>", s)
        m = re.search(r"<NextContinuationToken>([^<]*)", s)
        if not m:
            break
        tok = m.group(1)
    return keys, [p for p in prefs if p != prefix]


def layer_polygons(xml_bytes):
    from matplotlib.path import Path as MPath
    root = ET.fromstring(xml_bytes)
    out = {}
    for ann in root.iter("Annotation"):
        polys = []
        for reg in ann.iter("Region"):
            if reg.get("NegativeROA") == "1":
                continue
            v = [(float(p.get("X")), float(p.get("Y"))) for p in reg.iter("V")]
            if len(v) >= 3:
                polys.append(MPath(np.array(v)))
        if polys:
            out[ann.get("Name")] = polys
    return out


def _inside(polys, x0, y0, size):
    g = np.linspace(0, size, 5)
    pts = np.array([(x0 + a, y0 + b) for a in g for b in g])
    hit = np.zeros(len(pts), bool)
    for p in polys:
        hit |= p.contains_points(pts)
    return hit.mean() >= 0.95


def pick_donors(tab):
    if (RAW / "donors.json").exists():
        return json.loads((RAW / "donors.json").read_text())
    _, donors = _ls("middle-temporal-gyrus/")
    slides = {}
    for dp in donors:
        _, sl = _ls(dp)
        i6 = [p for p in sl if p.rstrip("/").endswith("-I6")]
        if i6:
            name = i6[0].rstrip("/").rsplit("/", 1)[-1]
            slides[dp.rstrip("/").rsplit("/", 1)[-1]] = i6[0] + name
    gm = tab[tab["analysis region"] == "Grey matter"].set_index("Donor ID")[COL_D]
    cand = sorted([d for d in slides if d in gm.index and np.isfinite(gm[d])], key=lambda d: (gm[d], d))
    idx = sorted(set(int(round(x)) for x in np.linspace(0, len(cand) - 1, N_DONORS)))
    pick = {cand[i]: slides[cand[i]] for i in idx}
    (RAW / "donors.json").write_text(json.dumps({"n_candidates": len(cand), "picked": pick}, indent=1))
    return json.loads((RAW / "donors.json").read_text())


def fetch():
    import tifffile
    RAW.mkdir(parents=True, exist_ok=True)
    tp = RAW / "MTG_all-values.csv"
    if not tp.exists():
        tp.write_bytes(urllib.request.urlopen(BUCKET + TABLE, timeout=300).read())
    tab = pd.read_csv(tp)
    pk = pick_donors(tab)
    print("candidates", pk["n_candidates"], "picked", list(pk["picked"]), flush=True)
    rng = np.random.default_rng(SEED)
    tiles = RAW / "tiles"
    tiles.mkdir(exist_ok=True)
    log = []
    for donor, base in pk["picked"].items():
        if (tiles / f".{donor}.done").exists():
            continue
        t0 = time.time()
        ann = urllib.request.urlopen(BUCKET + urllib.parse.quote(base) + ".annotations", timeout=300).read()
        polys = layer_polygons(ann)
        fh = HTTPRangeFile(BUCKET + urllib.parse.quote(base) + ".svs")
        tf = tifffile.TiffFile(fh)
        page = tf.pages[0]
        mpp = float(re.search(r"MPP = ([0-9.]+)", page.description).group(1))
        H, W = page.imagelength, page.imagewidth
        for layer in LAYERS:
            if layer not in polys:
                log.append(f"{donor} {layer}: no polygon")
                continue
            verts = np.vstack([p.vertices for p in polys[layer]])
            (xmin, ymin), (xmax, ymax) = verts.min(0), verts.max(0)
            k = 0
            for size in SIZES:                  # thin layers (1, 2) do not hold a 1536 px tile: smaller, more tiles
                want = int(np.ceil(PER_LAYER * TILE ** 2 / size ** 2 - 1e-9))
                k, tries = 0, 0
                while k < want and tries < 20000:
                    tries += 1
                    x0 = rng.uniform(xmin, max(xmin, xmax - size))
                    y0 = rng.uniform(ymin, max(ymin, ymax - size))
                    if not _inside(polys[layer], x0, y0, size):
                        continue
                    x0, y0 = int(x0), int(y0)
                    if x0 < 0 or y0 < 0 or x0 + size > W or y0 + size > H:
                        continue
                    arr = read_region(fh, page, y0, x0, size, size)
                    res = 1e4 / mpp
                    tifffile.imwrite(tiles / f"{donor}_{layer}_t{k + 1}.tif", arr, photometric="rgb",
                                     compression="zlib", resolution=(res, res), resolutionunit="CENTIMETER")
                    log.append(f"{donor} {layer} t{k + 1}: x={x0} y={y0} size={size} mpp={mpp}")
                    k += 1
                if k == want:
                    break
                for f in tiles.glob(f"{donor}_{layer}_t*.tif"):     # not enough at this size: retry smaller
                    f.unlink()
                log.append(f"{donor} {layer}: only {k} of {want} tiles of {size} px fit")
        (tiles / f".{donor}.done").write_text("ok")
        print(f"{donor}: {time.time() - t0:.0f} s", flush=True)
    (RAW / "tiles_log.txt").write_text("\n".join(log) + "\n")
    print(reference().round(2).to_string())


def reference():
    tab = pd.read_csv(RAW / "MTG_all-values.csv")
    pk = json.loads((RAW / "donors.json").read_text())["picked"]
    rows = []
    for d in pk:
        if d in EXCLUDED:
            continue
        r = tab[tab["Donor ID"] == d].set_index("analysis region")
        for layer in LAYERS + ["Grey matter"]:
            if layer in r.index:
                rows.append({"donor": d, "layer": layer, "objects_per_mm2": float(r.loc[layer, COL_D]) * 1e6,
                             "avg_object_area_um2": float(r.loc[layer, COL_A])})
    return pd.DataFrame(rows)


def build():
    shutil.rmtree(TASKD, ignore_errors=True)
    TASKD.mkdir(parents=True, exist_ok=True)
    for p in sorted((RAW / "tiles").glob("*.tif")):
        if p.name.split("_")[0] in EXCLUDED:
            continue
        dst = TASKD / p.name
        if not dst.exists():
            try:
                os.link(p, dst)
            except OSError:
                shutil.copy2(p, dst)
    (TASKD / "task.md").write_text(SHEET)
    print("task written:", TASKD, len(list(TASKD.glob("*.tif"))), "tiles")


def module(posthoc=False):
    """posthoc=True: a second arm written AFTER the primary run was scored (label module_posthoc), with a plaque-sized
    object (diameter_um=20, min_size_um2=50: textbook plaque sizes, 10-100 um, not taken from the HALO table) to see
    whether the object size alone explains the primary failure. Not the task's accuracy."""
    global MODD
    if posthoc:
        MODD = MODD.parent / (TASK + "_posthoc")
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import ihc
    shutil.rmtree(MODD, ignore_errors=True)
    MODD.mkdir(parents=True)
    t0 = time.time()
    files = sorted(TASKD.glob("*.tif"))
    s = ihc.IhcSession(ArtifactStore(MODD / "_run"))
    s.figures = False
    s.load(files, modality="brightfield")
    s.qc()
    if posthoc:
        res = s.count_objects("dab", method="threshold", threshold="auto", diameter_um=20, min_size_um2=50)
    else:
        # the options the sheet names (see the docstring): plaques/deposits, a blue second chromogen, per tissue area
        res = s.count_objects("dab", method="threshold", threshold="auto", object_type="plaque",
                              second_chromogen="blue", within="tissue")
    rows = []
    for r in res["images"]:
        n = r["image"]
        m = re.match(r"^(H\d+\.\d+\.\d+)_(Layer[0-9-]+)_t\d+", n)
        img = s.images[n]
        area_mm2 = r.get("area_mm2")
        if area_mm2 is None:
            px = img.pixel_size_um or 0.5016
            area_mm2 = img.shape[0] * img.shape[1] * px * px / 1e6
        # per-object areas from the module's object table artifact (um^2)
        areas = []
        art = MODD / "_run" / "artifacts" / f"ihc__{n}__dab_objects__objects.csv"
        if art.exists():
            ot = pd.read_csv(art)
            if "area_um2" in ot.columns:
                areas = ot["area_um2"].astype(float).tolist()
        rows.append({"image": n, "donor": m.group(1), "layer": m.group(2), "objects": r["count"],
                     "tissue_mm2": float(area_mm2), "areas": areas})
    df = pd.DataFrame(rows)
    lay = []
    for (d, l), g in df.groupby(["donor", "layer"]):
        a = [x for xs in g.areas for x in xs]
        lay.append({"donor": d, "layer": l, "objects": int(g.objects.sum()), "tissue_mm2": round(g.tissue_mm2.sum(), 4),
                    "objects_per_mm2": g.objects.sum() / g.tissue_mm2.sum(),
                    "median_object_area_um2": float(np.median(a)) if a else None})
    pd.DataFrame(lay).to_csv(MODD / "layers.csv", index=False)
    dn = df.groupby("donor").apply(lambda g: g.objects.sum() / g.tissue_mm2.sum(), include_groups=False)
    pd.DataFrame({"donor": dn.index, "objects_per_mm2": dn.values}).to_csv(MODD / "donors.csv", index=False)
    find = [{"code": f.code, "severity": f.severity, "message": f.message[:300]} for f in s.verify()]
    codes = {}
    for f in find:
        codes[f["code"]] = codes.get(f["code"], 0) + 1
    meta = {"seconds": round(time.time() - t0, 1), "first_image_result": res["images"][0], "finding_counts": codes,
            "findings": find[:30]}
    (MODD / "module_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    print("module", meta["seconds"], "s; findings", codes)
    score(MODD, "module_posthoc" if posthoc else "module")


def score(run, label="run"):
    from scipy.stats import spearmanr
    run = Path(run)
    ref = reference()
    q, notes = [], []
    lay = _read(run, "layers.csv")
    got = {}
    gota = {}
    if lay is not None and len(lay):
        dc, lc = _col(lay, "donor"), _col(lay, "layer")
        vc = _col(lay, "objects_per_mm2", "density_per_mm2", "plaques_per_mm2", "density")
        ac = _col(lay, "median_object_area_um2", "object_area_um2", "mean_object_area_um2")
        if dc and lc and vc:
            for _, r in lay.iterrows():
                k = (str(r[dc]).strip(), str(r[lc]).strip().replace(" ", ""))
                got[k] = pd.to_numeric(r[vc], errors="coerce")
                if ac:
                    gota[k] = pd.to_numeric(r[ac], errors="coerce")
    else:
        notes.append("layers.csv missing: accuracy 0")
    errs = []
    src = "SEA-AD MTG table 2025-09-22, 'number of 6e10 positive objects per area' x 1e6"
    for _, r in ref[ref.layer != "Grey matter"].iterrows():
        g = got.get((r.donor, r.layer))
        rv = r.objects_per_mm2
        if g is None or not np.isfinite(g):
            e = 1.0
        elif rv == 0:
            e = 0.0 if g == 0 else 1.0
        else:
            e = abs(g - rv) / rv
        errs.append(min(e, 10))
        q.append({"quantity": f"{r.donor} {r.layer} objects_per_mm2", "reference": round(rv, 2),
                  "got": None if g is None or not np.isfinite(g) else round(float(g), 2),
                  "rel_err": None if g is None or not np.isfinite(g) or rv == 0 else round((g - rv) / rv, 3),
                  "ok": e <= 0.3, "source": src + f" ({r.layer})"})
    med = float(np.median(errs)) if errs else 1.0
    acc = float(np.clip(1 - med, 0, 1)) if lay is not None else 0.0
    q.insert(0, {"quantity": "median |rel err| of donor x layer density (20)", "reference": 0.0, "got": round(med, 3),
                 "diff": round(med, 3), "ok": med <= 0.3, "source": src})
    # donors pooled vs Grey matter
    don = _read(run, "donors.csv")
    gd = {}
    if don is not None and len(don):
        dc, vc = _col(don, "donor"), _col(don, "objects_per_mm2", "density_per_mm2", "density")
        if dc and vc:
            gd = {str(a).strip(): pd.to_numeric(b, errors="coerce") for a, b in zip(don[dc], don[vc])}
    gm = ref[ref.layer == "Grey matter"]
    pairs = []
    for _, r in gm.iterrows():
        g = gd.get(r.donor)
        if g is not None and np.isfinite(g):
            pairs.append((r.objects_per_mm2, float(g)))
        q.append({"quantity": f"{r.donor} pooled objects_per_mm2 vs Grey matter", "reference": round(r.objects_per_mm2, 2),
                  "got": None if g is None or not np.isfinite(g) else round(float(g), 2),
                  "rel_err": None if g is None or not np.isfinite(g) or r.objects_per_mm2 == 0 else
                  round((g - r.objects_per_mm2) / r.objects_per_mm2, 3),
                  "ok": g is not None and np.isfinite(g) and r.objects_per_mm2 > 0 and
                  abs(g - r.objects_per_mm2) / r.objects_per_mm2 <= 0.3,
                  "source": "SEA-AD MTG table, Grey matter row (all layers, whole slide)"})
    if len(pairs) >= 3:
        rho = float(spearmanr(*zip(*pairs)).correlation)
        q.append({"quantity": "spearman rho across donors (pooled vs Grey matter)", "reference": 1.0,
                  "got": round(rho, 3), "diff": round(rho - 1, 3), "ok": rho >= 0.8, "source": "as above"})
    # object size
    ar = []
    for _, r in ref[ref.layer != "Grey matter"].iterrows():
        g = gota.get((r.donor, r.layer))
        if g is not None and np.isfinite(g) and np.isfinite(r.avg_object_area_um2) and r.avg_object_area_um2 > 0:
            ar.append(g / r.avg_object_area_um2)
    if ar:
        q.append({"quantity": "object area ratio (analysis median / HALO average), median over layers",
                  "reference": 1.0, "got": round(float(np.median(ar)), 3), "rel_err": round(float(np.median(ar)) - 1, 3),
                  "ok": abs(np.median(ar) - 1) <= 0.3,
                  "source": "SEA-AD MTG table 'average 6e10 positive object area' (a mean; the analysis gives a median)"})
    notes.append(f"excluded donors: {EXCLUDED}")
    notes.append("tiles cover ~2 x 1536^2 px per layer (~1.2 mm^2), HALO the whole layer: sampling error is part of the error.")
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2024, "assay": "brightfield IHC (DAB object density)",
           "label": label, "accuracy": round(acc, 4),
           "accuracy_formula": "1 - median |rel err| of the 20 donor x layer 6e10 object densities vs HALO, clipped",
           "quantities": q, "notes": notes}
    outd = HERE / "results"
    outd.mkdir(exist_ok=True)
    (outd / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("task", "accuracy")}))
    for x in q:
        print({k: x.get(k) for k in ("quantity", "reference", "got", "rel_err", "diff")})
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    if a[0] == "fetch":
        fetch()
    elif a[0] == "build":
        build()
    elif a[0] == "module":
        module(posthoc="--posthoc" in a)
    elif a[0] == "score":
        lab = a[a.index("--label") + 1] if "--label" in a else "run"
        score(a[1], lab)
    else:
        raise SystemExit(__doc__)
