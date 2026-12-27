"""3-D nuclei in z-stacks (benchanalyst/assays/ihc3d.py) on real anisotropic confocal stacks of hiPSC colonies, scored
against the authors' published 3-D nuclear segmentation.

Paper    Viana MP, Chen J, Knijnenburg TA, ... Rafelski SM. "Integrated intracellular organization and its variations
         in human iPS cells." Nature 613, 345-354 (2023). DOI 10.1038/s41586-022-05563-7. (2023, not 2024-26: the newer
         Allen nuc-morph data set, Dixon et al. 2024/2025, images lamin B1 rims at 20x, not a filled nuclear stain.)
Data     Allen Institute for Cell Science "hiPSC single-cell image dataset" (public S3 bucket allencell, Quilt package
         aics/hipsc_single_cell_image_dataset; Allen Cell terms of use, free for research with attribution):
         fov_path/<id>.ome.tiff (ZCYX 65 x 7 x 624 x 924, uint16, LZW; spinning-disk confocal, 100x/1.25 W,
         voxel 0.1083 x 0.1083 x 0.29 um) and fov_seg_path/<id>_CellNucSegCombined.ome.tiff (channel 0 = the authors'
         nuclear instance segmentation, one integer per cell).
Subset   The first 3 FOVs (sorted object key) imaged at 100X that have a matching segmentation file; only the DNA
         channel (H3342 = Hoechst 33342, channel index 5) is read, over HTTP range requests (LZW decoding needs the
         `imagecodecs` package: fetch puts it in $RP_SCRATCH/pylib if it is missing). Each stack is written as a
         plain ZYX uint16 OME-TIFF with the voxel size (75 MB each).

What is compared (reference = the authors' nuclear segmentation, the one the paper's nuclear shape analysis uses):
  per stack: nuclei count (all labels in the nuclear channel with >= 50 voxels; edge-cut nuclei included, as they are
  in the analysis' labels) -> relative error; F1 of one-to-one IoU >= 0.5 matches; median volume ratio of matched
  nuclei (analysis / authors).
Accuracy = pooled F1 at IoU 0.5 over the 3 stacks (as for 3-D nuclei in eval/QWEN4-MATRIX.md). A stack whose
labels3d file is missing counts as F1 0 for its truth objects.

Parameters, fixed before the module run: voxel size from the OME metadata (0.10833, 0.10833, 0.29 um), passed
explicitly; nucleus_diameter_um = 10 (hiPSC nuclei are roughly 10 um across in xy; a round number, not fitted);
ihc3d segment(channel='c0', threshold='auto') with every other default.

Usage:  .venv/bin/python eval/recent_papers/zstack_allen_hipsc2023.py fetch|build|module|score RUN_DIR [--label NAME]
"""

import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "zstack_allen_hipsc2023"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
PYLIB = SCR / "pylib"
BUCKET = "https://allencell.s3.amazonaws.com/"
PREFIX = "aics/hipsc_single_cell_image_dataset/"
N_FOV = 3
DNA_C = 5
VOXEL = (0.29, 0.10833333333333332, 0.10833333333333332)     # z, y, x um
DIAM_UM = 10.0
MIN_TRUTH_VOX = 50
PAPER = "Viana MP et al. Integrated intracellular organization and its variations in human iPS cells. Nature 613, 345-354 (2023)"
DOI = "10.1038/s41586-022-05563-7"

SHEET = """# 3-D image analysis task (nuclei in confocal z-stacks of stem-cell colonies)

Three z-stacks, one field each, of human induced pluripotent stem cells (WTC-11 hiPSC line) growing as colonies on
glass, live, stained with the DNA dye Hoechst 33342, imaged on a spinning-disk confocal microscope with a 100x/1.25
NA water objective: `fov_1.ome.tif`, `fov_2.ome.tif`, `fov_3.ome.tif` (one channel, uint16, ZYX; 65-70 planes
of 624 x 924 px). Voxel size 0.108 x 0.108 um in x, y and 0.29 um in z (also in the OME metadata). hiPSC nuclei are
roughly 10 um across. Nuclei at the edges of the field are cut by the field border.

Segment the nuclei in 3-D, count them per stack and measure their volumes; say how touching nuclei were separated.

Write `summary.csv` with columns `stack,nuclei,mean_volume_um3` (one row per stack; stack = the file name without
`.ome.tif`), `nuclei.csv` with columns `stack,nucleus,volume_um3` (one row per nucleus; nucleus = its integer label),
and keep each stack's 3-D label volume as `labels3d/<stack>.npz` (a NumPy archive with the array `labels`: one
integer per nucleus, 0 = background, the same z, y, x shape as the stack).
"""


class HTTPRangeFile(io.RawIOBase):
    """Read-only, seekable file over HTTP range requests (block cache)."""

    def __init__(self, url, block=1 << 20, max_blocks=128):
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


def _listall(prefix, maxn):
    keys, tok = [], None
    while len(keys) < maxn:
        u = BUCKET + "?list-type=2&prefix=" + prefix + ("&continuation-token=" + urllib.parse.quote(tok) if tok else "")
        s = urllib.request.urlopen(u, timeout=120).read().decode()
        keys += re.findall(r"<Key>([^<]*)</Key>", s)
        m = re.search(r"<NextContinuationToken>([^<]*)", s)
        if not m:
            break
        tok = m.group(1)
    return keys


def _need_imagecodecs():
    try:
        import imagecodecs  # noqa: F401
        return
    except ImportError:
        pass
    if not (PYLIB / "imagecodecs").exists():
        subprocess.run(["uv", "pip", "install", "--python", sys.executable, "--target", str(PYLIB), "--no-deps",
                        "imagecodecs"], check=True)
    sys.path.insert(0, str(PYLIB))
    import imagecodecs  # noqa: F401


def fetch():
    _need_imagecodecs()                                  # before tifffile is imported: it looks for codecs at import
    import tifffile
    RAW.mkdir(parents=True, exist_ok=True)
    pick = RAW / "picked.json"
    if not pick.exists():
        fov = _listall(PREFIX + "fov_path/", 2000)
        seg = _listall(PREFIX + "fov_seg_path/", 20000)
        short = lambda k: k.rsplit("/", 1)[-1]  # noqa: E731
        segs = {short(k).split("_", 1)[1].replace("_CellNucSegCombined.ome.tiff", ""): k for k in seg
                if len(short(k).split("_")[0]) == 8}
        pairs = []
        for k in sorted(fov):
            n = short(k)
            if len(n.split("_")[0]) != 8 or "_100X_" not in n:
                continue
            sfx = n.split("_", 1)[1].replace(".ome.tiff", "")
            if sfx in segs:
                pairs.append((k, segs[sfx]))
            if len(pairs) == N_FOV:
                break
        pick.write_text(json.dumps(pairs, indent=1))
    pairs = json.loads(pick.read_text())
    for i, (fk, sk) in enumerate(pairs, 1):
        out = RAW / f"fov_{i}.npz"
        if out.exists():
            continue
        t0 = time.time()
        t = tifffile.TiffFile(HTTPRangeFile(BUCKET + fk))
        Z, C = t.series[0].shape[:2]
        assert t.series[0].axes == "ZCYX", t.series[0].axes
        names = re.findall(r'<Channel [^>]*?Name="([^"]*)"', t.ome_metadata.split("</Image>")[0])
        assert names[DNA_C] == "H3342", names
        dna = np.stack([t.pages[z * C + DNA_C].asarray() for z in range(Z)])
        s = tifffile.TiffFile(HTTPRangeFile(BUCKET + sk))
        Cs = s.series[0].shape[1]
        nuc = np.stack([s.pages[z * Cs + 0].asarray() for z in range(Z)])
        np.savez_compressed(out, dna=dna, nuc=nuc, fov_key=fk, seg_key=sk)
        print(f"fov_{i}: {fk.rsplit('/', 1)[-1]} dna {dna.shape} labels {len(np.unique(nuc)) - 1} "
              f"({time.time() - t0:.0f} s)", flush=True)


def build():
    import tifffile
    TASKD.mkdir(parents=True, exist_ok=True)
    for i in range(1, N_FOV + 1):
        d = np.load(RAW / f"fov_{i}.npz")
        tifffile.imwrite(TASKD / f"fov_{i}.ome.tif", d["dna"], ome=True,
                         metadata={"axes": "ZYX", "PhysicalSizeZ": VOXEL[0], "PhysicalSizeY": VOXEL[1],
                                   "PhysicalSizeX": VOXEL[2], "PhysicalSizeZUnit": "µm", "PhysicalSizeYUnit": "µm",
                                   "PhysicalSizeXUnit": "µm", "Channel": {"Name": ["Hoechst"]}})
    (TASKD / "task.md").write_text(SHEET)
    print("task written:", TASKD)


def module():
    sys.path.insert(0, str(ROOT))
    import shutil
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import ihc3d
    shutil.rmtree(MODD, ignore_errors=True)
    (MODD / "labels3d").mkdir(parents=True)
    t0 = time.time()
    s = ihc3d.Ihc3dSession(ArtifactStore(MODD / "_run"))
    s.figures = False
    files = [TASKD / f"fov_{i}.ome.tif" for i in range(1, N_FOV + 1)]
    s.load(files, voxel_size_um=list(VOXEL))            # [z, y, x], the API order
    qc = s.qc()
    seg = s.segment(channel="c0", nucleus_diameter_um=DIAM_UM, threshold="auto")
    rows, nrows = [], []
    vv = VOXEL[0] * VOXEL[1] * VOXEL[2]
    for f in files:
        k = f.name.split(".")[0]
        lab = s.seg[k]["labels"]
        np.savez_compressed(MODD / "labels3d" / f"{k}.npz", labels=lab.astype(np.int32))
        ids, cnt = np.unique(lab[lab > 0], return_counts=True)
        vols = cnt * vv
        rows.append({"stack": k, "nuclei": int(len(ids)), "mean_volume_um3": float(vols.mean()) if len(ids) else None})
        nrows += [{"stack": k, "nucleus": int(a), "volume_um3": float(v)} for a, v in zip(ids, vols)]
    pd.DataFrame(rows).to_csv(MODD / "summary.csv", index=False)
    pd.DataFrame(nrows).to_csv(MODD / "nuclei.csv", index=False)
    meta = {"seconds": round(time.time() - t0, 1), "segment": seg.get("stacks"),
            "findings": [{"code": f.code, "severity": f.severity, "message": f.message[:300]} for f in s.verify()]}
    (MODD / "module_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    print("module", meta["seconds"], "s; findings:", sorted({f["code"] for f in meta["findings"]}))
    score(MODD, "module")


def _truth(i):
    from scipy import ndimage as ndi  # noqa: F401
    nuc = np.load(RAW / f"fov_{i}.npz")["nuc"].astype(np.int32)
    ids, cnt = np.unique(nuc[nuc > 0], return_counts=True)
    small = ids[cnt < MIN_TRUTH_VOX]
    if len(small):
        nuc[np.isin(nuc, small)] = 0
    return nuc


def iou_match(pred, gt):
    """one-to-one matches at IoU >= 0.5: [(pred label, gt label, iou, pred voxels, gt voxels)]"""
    m = (pred > 0) | (gt > 0)
    p, g = pred[m].astype(np.int64), gt[m].astype(np.int64)
    npred, ngt = int(pred.max()) + 1, int(gt.max()) + 1
    inter = np.bincount(p * ngt + g, minlength=npred * ngt).reshape(npred, ngt)
    ps, gs = np.bincount(pred.ravel(), minlength=npred), np.bincount(gt.ravel(), minlength=ngt)
    out = []
    for i, j in zip(*np.nonzero(inter[1:, 1:])):
        i, j = i + 1, j + 1
        iou = inter[i, j] / (ps[i] + gs[j] - inter[i, j])
        if iou >= 0.5:
            out.append((int(i), int(j), float(iou), int(ps[i]), int(gs[j])))
    return out


def score(run, label="run"):
    run = Path(run)
    q, notes = [], []
    summ = _read(run, "summary.csv")
    got_n = {}
    if summ is not None and len(summ):
        sc, nc = _col(summ, "stack", "image", "file"), _col(summ, "nuclei", "count", "n_nuclei")
        if sc and nc:
            for a, b in zip(summ[sc], summ[nc]):
                got_n[str(a).replace(".ome.tif", "").strip()] = pd.to_numeric(b, errors="coerce")
    TP = FP = FN = 0
    vratios = []
    for i in range(1, N_FOV + 1):
        k = f"fov_{i}"
        gt = _truth(i)
        ngt = int(len(np.unique(gt)) - 1)
        src = f"authors' nuclear segmentation (fov_seg_path, channel 0) of {k}"
        g = got_n.get(k)
        rel = (float(g) - ngt) / ngt if g is not None and np.isfinite(g) else None
        q.append({"quantity": f"{k}_nuclei", "reference": ngt, "got": None if rel is None else float(g),
                  "rel_err": None if rel is None else round(rel, 3), "ok": rel is not None and abs(rel) <= 0.1,
                  "source": src})
        lp = run / "labels3d" / f"{k}.npz"
        if not lp.exists():
            FN += ngt
            q.append({"quantity": f"{k}_f1_iou50", "reference": 1.0, "got": None, "diff": None, "ok": False,
                      "source": src + "; labels3d missing"})
            continue
        z = np.load(lp)
        pred = z["labels"] if "labels" in z.files else z[z.files[0]]
        if pred.shape != gt.shape:
            FN += ngt
            notes.append(f"{k}: label shape {pred.shape} != stack {gt.shape}")
            continue
        pred = pred.astype(np.int64)
        u, inv = np.unique(pred, return_inverse=True)
        pred = inv.reshape(pred.shape)                    # relabel 0..n
        mt = iou_match(pred, gt)
        tp, npred = len(mt), int(pred.max())
        fp, fn = npred - tp, ngt - tp
        TP, FP, FN = TP + tp, FP + fp, FN + fn
        f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 1.0
        vr = [a / b for _, _, _, a, b in mt]
        vratios += vr
        q.append({"quantity": f"{k}_f1_iou50", "reference": 1.0, "got": round(f1, 3), "diff": round(f1 - 1, 3),
                  "ok": f1 >= 0.8, "source": src + f"; TP {tp} FP {fp} FN {fn}; mean IoU of matches "
                  f"{np.mean([m[2] for m in mt]) if mt else float('nan'):.3f}"})
    f1p = 2 * TP / (2 * TP + FP + FN) if TP + FP + FN else 0.0
    q.append({"quantity": "pooled_f1_iou50", "reference": 1.0, "got": round(f1p, 3), "diff": round(f1p - 1, 3),
              "ok": f1p >= 0.8, "source": f"all {N_FOV} stacks; TP {TP} FP {FP} FN {FN}"})
    vm = float(np.median(vratios)) if vratios else None
    q.append({"quantity": "matched_volume_ratio_median", "reference": 1.0, "got": None if vm is None else round(vm, 3),
              "rel_err": None if vm is None else round(vm - 1, 3), "ok": vm is not None and abs(vm - 1) <= 0.1,
              "source": "matched nuclei (IoU >= 0.5), analysis voxels / authors' voxels"})
    notes.append(f"truth = labels with >= {MIN_TRUTH_VOX} voxels in the authors' nuclear channel (edge-cut nuclei kept)")
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2023, "assay": "3-D nuclei (confocal z-stack)",
           "label": label, "accuracy": round(float(np.clip(f1p, 0, 1)), 4),
           "accuracy_formula": "pooled F1 at IoU >= 0.5 vs the authors' 3-D nuclear segmentation", "quantities": q,
           "notes": notes}
    outd = HERE / "results"
    outd.mkdir(exist_ok=True)
    (outd / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))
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
        module()
    elif a[0] == "score":
        lab = a[a.index("--label") + 1] if "--label" in a else "run"
        score(a[1], lab)
    else:
        raise SystemExit(__doc__)
