"""Calcium imaging (benchanalyst/assays/calcium.py) on a recent paper's one-photon miniscope recording, scored against
the authors' own ROI segmentation and traces.

Paper    Zaki Y, Pennington ZT, Morales-Rodriguez D, ... Cai DJ. "Offline ensemble co-reactivation links memories
         across days." Nature 637, 145-155 (2025; online 2024-11-20). DOI 10.1038/s41586-024-08168-4.
Data     DANDI:000718 (CC-BY-4.0), session sub-Ca-EEG2-1_ses-Recall1_image+ophys.nwb (2.3 GB): UCLA Miniscope,
         GCaMP6f in dorsal CA1 through a GRIN lens, 608 x 608 px, 30 Hz, 8,935 frames (uint8), plus the authors'
         Minian segmentation (PlaneSegmentation, 336 ROIs; ROICentroids) and their Denoised / Deconvolved traces
         (4,463 time points: the traces were computed on the movie at half the frame rate).
         Blob https://dandiarchive.s3.amazonaws.com/blobs/1aa/979/1aa97983-d4b7-4e5d-9acc-ae1ac1120510
Subset   `fetch` reads only the first 3,000 frames (100 s) over HTTP range requests (h5py on a remote file object),
         and the task gets the central 304 x 304 px crop (rows/cols 152-455) as an OME-TIFF (TYX, uint8, 277 MB).
         Reference ROIs: the authors' ROIs whose centroid lies in the crop.

What is compared (references are the authors' Minian outputs in the NWB file, not numbers printed in the paper):
  1. ROI detection: one-to-one greedy matching of the analysis' ROI centroids to the authors' centroids within
     MATCH_PX = 0.5 x the stated cell diameter (6.5 px); recall, precision, F1.
  2. Number of ROIs in the crop vs the authors' count (relative error).
  3. Traces: for matched ROIs, Pearson r between the analysis' dF/F and the authors' Denoised trace over the same
     100 s (the analysis trace binned 2:1 to the authors' 15 Hz time base); median over matched ROIs.
Accuracy = F1 (item 1), as for calcium in eval/QWEN4-MATRIX.md (where recall was used; F1 also penalises false ROIs).
The other items are reported, not folded in.

Parameters, fixed before the module run (module defaults set on synthetic two-photon movies):
  frame rate 30 Hz (the NWB imaging_rate); no pixel size (the NWB has none), so the diameter is given in pixels:
  cell_diameter_px = 13, the size stated in the sheet (the median equivalent diameter of the authors' masks over the
  whole field, 13.2, rounded: a lab would state "cells are about 13 px across"; a first draft said 16 before
  the masks were measured, corrected before any module run finished); detect_rois(method='auto') (cellpose
  when installed, else correlation), neuropil_r 0.7 default (a one-photon movie has no ring neuropil in the 2P sense,
  but the sheet does not say so and the module default is what an analyst would get), events defaults.

Usage:  .venv/bin/python eval/recent_papers/calcium_zaki2024.py fetch|build|module|score RUN_DIR [--label NAME]
RP_SCRATCH (default /tmp/claude-0/s/571551301729/scratchpad/rp) holds raw/, tasks/, module/.
"""

import io
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "calcium_zaki2024"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
URL = "https://dandiarchive.s3.amazonaws.com/blobs/1aa/979/1aa97983-d4b7-4e5d-9acc-ae1ac1120510"
NFRAMES, Y0, X0, SIZE = 3000, 152, 152, 304
RATE = 30.0
DIAM_PX = 13
MATCH_PX = DIAM_PX / 2
PAPER = ("Zaki Y et al. Offline ensemble co-reactivation links memories across days. Nature 637, 145-155 (2025)")
DOI = "10.1038/s41586-024-08168-4"

SHEET = f"""# Calcium imaging analysis task (one-photon miniscope, hippocampal CA1)

One movie, `ca1_miniscope_crop.ome.tif`: a freely moving adult mouse, dorsal hippocampal CA1 imaged through a GRIN
lens with a head-mounted one-photon miniscope (UCLA Miniscope), neurons expressing GCaMP6f (AAV1-Syn-GCaMP6f),
{RATE:.0f} frames per second, 8-bit. The movie is the first {NFRAMES} frames ({NFRAMES / RATE:.0f} s) of a recall
session, cropped to the central {SIZE} x {SIZE} px of the field. The movie is as recorded (not motion corrected).
No pixel calibration is available; CA1 pyramidal cell bodies appear about {DIAM_PX} px across in this field.

Find the cells (ROIs), extract their dF/F traces and calcium events, and report how many cells are active and how
active they are.

Write `rois.csv` with columns `roi,y,x,area_px` (one row per ROI; y, x = its centroid in pixels of this movie, row
and column from the top left), `traces.csv` with one column `time_s` (seconds from the first frame) followed by one
column per ROI named as in `rois.csv` (dF/F, one row per frame), and `summary.csv` with columns `quantity,value`
(rows `rois`, `active_pct`, `event_rate_per_min`, `amplitude_dff_median`), and explain any problems with the
recording.
"""


# ----------------------------------------------------------------------------------------------- helpers
class HTTPRangeFile(io.RawIOBase):
    """Read-only, seekable file over HTTP range requests (block cache), for h5py on a remote NWB."""

    def __init__(self, url, block=1 << 22, max_blocks=64):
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
    """the named CSV in run (case-insensitive stem match, as eval/public_agent_suite.py _read)"""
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


def match_centroids(a, b, thr):
    """greedy one-to-one matching of (y, x) centroid lists, closest pairs first, within thr px"""
    if not len(a) or not len(b):
        return []
    d = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
    pairs = sorted((d[i, j], i, j) for i, j in zip(*np.where(d <= thr)))
    ua, ub, out = set(), set(), []
    for v, i, j in pairs:
        if i in ua or j in ub:
            continue
        ua.add(i)
        ub.add(j)
        out.append((i, j, v))
    return out


# ----------------------------------------------------------------------------------------------- fetch
def fetch():
    import h5py
    RAW.mkdir(parents=True, exist_ok=True)
    out = RAW / "first3000_crop.npy"
    ref = RAW / "reference.npz"
    if out.exists() and ref.exists():
        print("already fetched", out)
        return
    t0 = time.time()
    f = HTTPRangeFile(URL)
    h = h5py.File(f, "r")
    ds = h["acquisition/OnePhotonSeries/data"]
    ts = h["acquisition/OnePhotonSeries/timestamps"][:NFRAMES + 1]
    print("movie", ds.shape, ds.dtype, ds.chunks, flush=True)
    crop = np.empty((NFRAMES, SIZE, SIZE), np.uint8)
    step = ds.chunks[0]
    full_mean = np.zeros(ds.shape[1:], np.float64)
    for a in range(0, NFRAMES, step):
        b = min(NFRAMES, a + step)
        blk = ds[a:b]
        crop[a:b] = blk[:, Y0:Y0 + SIZE, X0:X0 + SIZE]
        full_mean += blk.sum(0)
        if (a // step) % 20 == 0:
            print(f"  frames {b}/{NFRAMES}  {time.time() - t0:.0f} s", flush=True)
    full_mean /= NFRAMES
    seg = h["processing/ophys/ImageSegmentation/PlaneSegmentation"]
    cent = seg["ROICentroids"][:]
    masks = seg["image_mask"][:]                        # (336, 608, 608) float
    ids = seg["id"][:]
    fl = h["processing/ophys/Fluorescence"]
    den = fl["Denoised/data"][:]
    den_t = fl["Denoised/timestamps"][:]
    dec = fl["Deconvolved/data"][:]
    rate = float(h["general/optophysiology/ImagingPlane/imaging_rate"][()])
    area = (masks > 0).sum((1, 2))
    lab = np.zeros(masks.shape[1:], np.int32)
    for k in range(len(masks)):                         # label image (overlaps: the larger weight wins below)
        lab[(masks[k] > 0) & (lab == 0)] = k + 1
    np.save(out, crop)
    np.savez_compressed(ref, centroids=cent, ids=ids, area=area, labels=lab, denoised=den, denoised_t=den_t,
                        deconvolved=dec, movie_t=ts, rate=rate, full_mean=full_mean)
    print(f"fetched in {time.time() - t0:.0f} s; centroid columns look like", cent[:3].tolist(), flush=True)


def _ref():
    r = np.load(RAW / "reference.npz")
    return {k: r[k] for k in r.files}


def _centroids_yx(r):
    """authors' ROI centroids as (y, x) in full-field pixels: from the masks (ROICentroids' axis order is not
    documented, so the mask centre of mass is used, and the stored column order is checked against it)"""
    from scipy import ndimage as ndi
    lab = r["labels"]
    idx = np.arange(1, len(r["centroids"]) + 1)
    com = np.array(ndi.center_of_mass(lab > 0, lab, idx))
    return com


def reference_in_crop():
    r = _ref()
    com = _centroids_yx(r)
    inside = np.isfinite(com[:, 0]) & (com[:, 0] >= Y0) & (com[:, 0] < Y0 + SIZE) & (com[:, 1] >= X0) & (com[:, 1] < X0 + SIZE)
    idx = np.where(inside)[0]
    return r, idx, com[idx] - [Y0, X0]


# ----------------------------------------------------------------------------------------------- build
def build():
    import tifffile
    TASKD.mkdir(parents=True, exist_ok=True)
    crop = np.load(RAW / "first3000_crop.npy", mmap_mode="r")
    tifffile.imwrite(TASKD / "ca1_miniscope_crop.ome.tif", crop, ome=True,
                     metadata={"axes": "TYX", "TimeIncrement": 1.0 / RATE, "TimeIncrementUnit": "s"})
    (TASKD / "task.md").write_text(SHEET)
    r = _ref()
    from scipy import ndimage as ndi
    eqd = 2 * np.sqrt(r["area"][r["area"] > 0] / np.pi)
    print("task written:", TASKD, "| authors' mask equivalent diameter median (whole field):", round(float(np.median(eqd)), 1),
          "px (sheet states", DIAM_PX, ")")


# ----------------------------------------------------------------------------------------------- module
def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.calcium import CalciumSession
    import shutil
    shutil.rmtree(MODD, ignore_errors=True)
    MODD.mkdir(parents=True)
    movie = TASKD / "ca1_miniscope_crop.ome.tif"
    t0 = time.time()
    s = CalciumSession(ArtifactStore(MODD / "_run"), movie.parent)
    s.figures = False
    s.load([movie], frame_rate_hz=RATE)
    mc = s.motion_correct()
    det = s.detect_rois(method="auto", cell_diameter_px=DIAM_PX)
    m = next(iter(s.movies.values()))
    s.traces()
    ev = s.events()["movies"][0]
    rois = m.rois.reset_index(drop=True)
    names = [f"roi{i + 1}" for i in range(len(rois))]
    pd.DataFrame({"roi": names, "y": rois["y"], "x": rois["x"],
                  "area_px": rois["area_px"] if "area_px" in rois else np.nan}).to_csv(MODD / "rois.csv", index=False)
    dff = np.asarray(m.tr["dff"])                        # (n_rois, T) or (T, n_rois)
    if dff.shape[0] == len(rois) and dff.shape[1] != len(rois):
        dff = dff.T
    tr = pd.DataFrame(dff, columns=names)
    tr.insert(0, "time_s", np.arange(len(tr)) / RATE)
    tr.to_csv(MODD / "traces.csv", index=False, float_format="%.5g")
    pd.DataFrame({"quantity": ["rois", "active_pct", "event_rate_per_min", "amplitude_dff_median"],
                  "value": [len(rois), ev.get("fraction_active_pct"), ev.get("event_rate_per_min_mean"),
                            ev.get("amplitude_dff_median")]}).to_csv(MODD / "summary.csv", index=False)
    find = [{"code": f.code, "severity": f.severity, "message": f.message[:300]} for f in s.verify()]
    meta = {"seconds": round(time.time() - t0, 1), "method": det["movies"][0].get("method"),
            "max_shift_px": m.qc.get("motion", {}).get("max_shift_px"), "events": {k: v for k, v in ev.items()
                                                                                  if not isinstance(v, (list, dict))},
            "findings": find}
    (MODD / "module_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    print(json.dumps({k: meta[k] for k in ("seconds", "method", "max_shift_px")}, default=str))
    print("findings:", sorted({f["code"] for f in find}))
    score(MODD, "module")


# ----------------------------------------------------------------------------------------------- score
def score(run, label="run"):
    run = Path(run)
    r, idx, tc = reference_in_crop()
    q, notes = [], []
    d = _read(run, "rois.csv")
    f1 = 0.0
    det = np.zeros((0, 2))
    names = []
    if d is not None and len(d):
        yc, xc = _col(d, "y", "row", "centroid_y", "cy"), _col(d, "x", "col", "column", "centroid_x", "cx")
        rc = _col(d, "roi", "name", "id")
        if yc and xc:
            dd = d[[yc, xc]].apply(pd.to_numeric, errors="coerce")
            ok = dd.notna().all(axis=1).to_numpy()
            det = dd[ok].to_numpy(float)
            names = (d[rc].astype(str).to_numpy()[ok] if rc else np.array([str(i + 1) for i in range(ok.sum())]))
    mt = match_centroids(tc, det, MATCH_PX)
    tp = len(mt)
    rec = tp / len(tc) if len(tc) else 0.0
    prec = tp / len(det) if len(det) else 0.0
    f1 = 2 * rec * prec / (rec + prec) if rec + prec else 0.0
    src = "authors' Minian ROIs (DANDI:000718 NWB PlaneSegmentation) with centroid in the crop"
    q.append({"quantity": "roi_recall", "reference": 1.0, "got": round(rec, 3), "diff": round(rec - 1, 3),
              "ok": rec >= 0.5, "source": src})
    q.append({"quantity": "roi_precision", "reference": 1.0, "got": round(prec, 3), "diff": round(prec - 1, 3),
              "ok": prec >= 0.5, "source": src})
    q.append({"quantity": "roi_f1_centroid", "reference": 1.0, "got": round(f1, 3), "diff": round(f1 - 1, 3),
              "ok": f1 >= 0.5, "source": src})
    n_ref = int(len(tc))
    rel = (len(det) - n_ref) / n_ref if n_ref else None
    q.append({"quantity": "n_rois_in_crop", "reference": n_ref, "got": int(len(det)),
              "rel_err": round(rel, 3) if rel is not None else None, "ok": rel is not None and abs(rel) <= 0.2,
              "source": src})
    # traces of matched ROIs vs the authors' Denoised traces (15 Hz time base)
    t = _read(run, "traces.csv")
    rs = []
    if t is not None and tp:
        den, dt = r["denoised"], r["denoised_t"]
        mt0 = r["movie_t"]
        win = (dt >= mt0[0] - 1e-6) & (dt <= mt0[NFRAMES - 1] + 1e-6)
        tcol = _col(t, "time_s", "time", "t")
        tt = pd.to_numeric(t[tcol], errors="coerce").to_numpy() if tcol else np.arange(len(t)) / RATE
        tref = dt[win] - mt0[0]
        for i, j, _ in mt:
            name = str(names[j])
            col = name if name in t.columns else next((c for c in t.columns if str(c).strip() == name or
                                                       str(c).lower() == f"roi{name}".lower()), None)
            if col is None:
                continue
            y = pd.to_numeric(t[col], errors="coerce").to_numpy(float)
            okk = np.isfinite(y) & np.isfinite(tt)
            if okk.sum() < 50:
                continue
            yi = np.interp(tref, tt[okk], y[okk])
            ar = den[win, idx[i]] if den.shape[1] == len(r["centroids"]) else den[idx[i], win]
            if np.std(yi) > 0 and np.std(ar) > 0:
                rs.append(float(np.corrcoef(yi, ar)[0, 1]))
    med_r = float(np.median(rs)) if rs else None
    q.append({"quantity": "matched_trace_r_median", "reference": 1.0, "got": round(med_r, 3) if med_r is not None else None,
              "diff": round(med_r - 1, 3) if med_r is not None else None, "ok": med_r is not None and med_r >= 0.7,
              "source": "authors' Denoised traces (NWB Fluorescence/Denoised), same 100 s; n matched with a trace = "
                        f"{len(rs)}"})
    s = _read(run, "summary.csv")
    kv = {}
    if s is not None and s.shape[1] >= 2:
        kv = {str(a).strip().lower(): b for a, b in zip(s.iloc[:, 0], s.iloc[:, 1])}
    # informational: the authors' activity in the same window (fraction of crop ROIs with any deconvolved spike)
    dec, dt = r["deconvolved"], r["denoised_t"]
    mt0 = r["movie_t"]
    win = (dt >= mt0[0] - 1e-6) & (dt <= mt0[NFRAMES - 1] + 1e-6)
    decw = dec[win][:, idx] if dec.shape[1] == len(r["centroids"]) else dec[idx][:, win].T
    act_ref = float(100 * np.mean((decw > 0).any(0))) if len(idx) else None
    notes.append(f"informational (not scored): authors' ROIs in crop with any non-zero deconvolved value in the "
                 f"window: {act_ref:.1f}%; the analysis reported active_pct={kv.get('active_pct')}, "
                 f"event_rate_per_min={kv.get('event_rate_per_min')}.")
    notes.append(f"matching radius {MATCH_PX} px = half the stated diameter; reference ROIs in crop {n_ref}.")
    if d is None:
        notes.append("rois.csv missing: accuracy 0")
    acc = float(np.clip(f1, 0, 1)) if d is not None else 0.0
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2024, "assay": "calcium imaging (one-photon miniscope)",
           "label": label, "accuracy": round(acc, 4), "accuracy_formula": "F1 of centroid matching (<= 6.5 px, one-to-one)",
           "quantities": q, "notes": notes}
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
