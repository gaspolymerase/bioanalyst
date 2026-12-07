"""Retrospective illumination (flat-field) correction for the image module (ihc.py), and the screening-plate
statistics (Z'-factor) that go with translocation readouts.

Flat field, the standard retrospective way (CellProfiler's CorrectIlluminationCalculate "all images", the
median-projection variant recommended by Singh et al., J Microsc 2014; a much simpler cousin of BaSiC,
Peng et al., Nat Commun 2017): every image of one channel in a batch was taken through the same optics,
so the shading they share is the illumination; the cells, which sit at different places in every field,
average out when enough fields are combined.

  1. each image of the channel, as a fraction of the camera range, minus the dark field (camera offset:
     0 unless given; 'auto' = the median over images of each image's 0.1th percentile), is reduced to at
     most ~256 px on its long side (block means) and smoothed with a Gaussian of sigma = 1/20 of the
     shorter side (removes the texture of single cells);
  2. the per-pixel median over the images is taken (robust to the bright cells of any one field);
  3. a smooth surface is fitted through it: a 2-D second-order polynomial (default; CellProfiler's "Fit
     polynomial" option), or a further Gaussian of sigma 1/10 of the side (method 'gaussian', CellProfiler's
     default "Gaussian filter"); it is brought back to full size and divided by its mean, so it is 1 on average
     (corrected intensities stay on the same scale), and floored at 0.05 so dark corners cannot blow up.

Applied as corrected = (raw - dark) / flat + dark, per channel, before segmentation and measurement.
At least MIN_IMAGES images per channel are needed to estimate it (cells must average out); with fewer,
the estimate holds the cells themselves and is not made.

Z' (Zhang, Chung & Oldenburg, J Biomol Screen 1999): 1 - 3 (sd_pos + sd_neg) / |mean_pos - mean_neg|.
The robust Z' uses median and 1.4826 x MAD. SSMD = (mean_pos - mean_neg) / sqrt(sd_pos^2 + sd_neg^2).
"""

import numpy as np
from scipy import ndimage as ndi

MIN_IMAGES = 8           # images per channel for a retrospective flat field (the auto default)
MIN_IMAGES_FORCED = 3    # below this even flatfield='on' cannot estimate one
SIGMA_FRAC = 0.10        # Gaussian sigma as a fraction of the shorter image side
WORK_PX = 256            # the estimate is made at about this size (long side)
FLOOR = 0.05
POLY_DEGREE = 2          # second order, as CellProfiler's "Fit Polynomial" smoothing
SHARED_RANGE_PCT = 10.0  # a flat field flatter than this: the batch shares no illumination pattern


def _reduce(x, f):
    if f <= 1:
        return x
    h, w = (x.shape[0] // f) * f, (x.shape[1] // f) * f
    return x[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3))


def _polyfit(img, deg):
    """Least-squares 2-D polynomial surface of total degree deg through img (coordinates scaled to -1..1), refit
    once without the pixels more than 3 robust SDs off (a few fields with bright clumps)."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w]
    y, x = (2 * yy / max(h - 1, 1) - 1).ravel(), (2 * xx / max(w - 1, 1) - 1).ravel()
    A = np.stack([x ** i * y ** j for i in range(deg + 1) for j in range(deg + 1 - i)], 1)
    z = img.ravel().astype(float)
    keep = np.ones(len(z), bool)
    for _ in range(2):
        coef, *_ = np.linalg.lstsq(A[keep], z[keep], rcond=None)
        res = z - A @ coef
        sd = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep])))
        keep = np.abs(res) <= 3 * sd if sd > 0 else keep
    return (A @ coef).reshape(h, w)


def estimate(planes, dark=0.0, sigma_frac=SIGMA_FRAC, method="polynomial"):
    """planes: list of 2-D float arrays (one channel, same shape, fraction of the camera range).
    method 'polynomial' (default): per-pixel median of lightly smoothed images (sigma = sigma_frac / 2 of the
    shorter side, removes cell texture), then a second-order 2-D polynomial surface fitted through it (follows
    vignetting into the corners, where a Gaussian is pulled toward the centre); 'gaussian': CellProfiler-style,
    median of images smoothed with sigma = sigma_frac of the shorter side.
    Returns (flat field at full size with mean 1, info dict)."""
    shape = planes[0].shape
    f = max(1, int(np.ceil(max(shape) / WORK_PX)))
    sig = max(1.0, sigma_frac * min(shape) / f)
    s0 = sig / 2 if method == "polynomial" else sig
    small = [ndi.gaussian_filter(_reduce(np.asarray(p, np.float32) - dark, f), s0, mode="nearest") for p in planes]
    med = np.median(np.stack(small), axis=0)
    if method == "polynomial":
        med = _polyfit(med, POLY_DEGREE)
    else:
        med = ndi.gaussian_filter(med, sig / 2, mode="nearest")
    med = np.clip(med, max(1e-9, 1e-3 * float(np.abs(med).max())), None)
    full = ndi.zoom(med, (shape[0] / med.shape[0], shape[1] / med.shape[1]), order=1, mode="nearest")
    full = full[:shape[0], :shape[1]]
    if full.shape != shape:                      # zoom rounding: pad with the edge
        full = np.pad(full, ((0, shape[0] - full.shape[0]), (0, shape[1] - full.shape[1])), mode="edge")
    full = full / float(full.mean())
    full = np.clip(full, FLOOR, None).astype(np.float32)
    rng = 100.0 * (float(full.max()) - float(full.min())) / float(full.max())
    return full, {"n_images": len(planes), "method": method, "sigma_px": round(s0 * f, 1), "work_scale": f,
                  "range_pct": round(rng, 1), "min": round(float(full.min()), 3), "max": round(float(full.max()), 3),
                  "corner_to_centre": round(float(np.mean([full[0, 0], full[0, -1], full[-1, 0], full[-1, -1]]) /
                                                  full[shape[0] // 2, shape[1] // 2]), 3)}


def auto_dark(planes):
    """A scalar camera offset: the median over images of each image's 0.1th percentile."""
    return float(np.median([np.quantile(p[::2, ::2], 0.001) for p in planes]))


def apply(plane, flat, dark=0.0):
    return (plane - dark) / flat + dark


def grid(flat, n=32):
    """The flat field on an n x n grid (a small table to store as an artifact)."""
    ys = np.linspace(0, flat.shape[0] - 1, n).round().astype(int)
    xs = np.linspace(0, flat.shape[1] - 1, n).round().astype(int)
    return flat[np.ix_(ys, xs)]


# ------------------------------------------------------------------ screening statistics
def zprime(pos, neg):
    """Z', robust Z', SSMD, signal/background and CVs of two control groups (arrays of per-well values)."""
    p = np.asarray(pos, float)
    n = np.asarray(neg, float)
    p, n = p[np.isfinite(p)], n[np.isfinite(n)]
    out = {"n_pos": int(len(p)), "n_neg": int(len(n))}
    if len(p) < 2 or len(n) < 2:
        out["reason"] = "fewer than 2 wells in a control group"
        return out
    mp, mn, sp, sn = p.mean(), n.mean(), p.std(ddof=1), n.std(ddof=1)
    d = abs(mp - mn)
    out.update({"mean_pos": float(mp), "mean_neg": float(mn), "sd_pos": float(sp), "sd_neg": float(sn),
                "zprime": float(1 - 3 * (sp + sn) / d) if d > 0 else float("-inf"),
                "ssmd": float((mp - mn) / np.sqrt(sp ** 2 + sn ** 2)) if sp + sn > 0 else float("inf"),
                "signal_to_background": float(mp / mn) if mn != 0 else float("nan"),
                "cv_pos_pct": float(100 * sp / abs(mp)) if mp else float("nan"),
                "cv_neg_pct": float(100 * sn / abs(mn)) if mn else float("nan")})
    mdp, mdn = np.median(p), np.median(n)
    rp, rn = 1.4826 * np.median(np.abs(p - mdp)), 1.4826 * np.median(np.abs(n - mdn))
    out["robust_zprime"] = float(1 - 3 * (rp + rn) / abs(mdp - mdn)) if mdp != mdn else float("-inf")
    return out
