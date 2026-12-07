"""1-D density summaries a text-only model can judge: peaks, valleys, tails.

The local model may not read plots, so each channel is described as numbers:
where the density peaks are, how deep the valley between two peaks is
(valley density / the smaller neighbouring peak; near 0 is a clean split, near
1 is no split), and where the density falls off on the right of the main
peak when there is no valley at all (a dim positive tail such as PI on live
cells).

Events piled on the lowest or highest value of a channel (FACSCalibur writes
many exact zeros) are counted separately and left out of the density, or the
pile-up would be reported as a peak.
"""

import numpy as np
from scipy.signal import find_peaks
from scipy.stats import gaussian_kde

GRID = 512
MAX_KDE_EVENTS = 20_000
MIN_PROMINENCE = 0.05  # on sqrt density, relative to its maximum: finds peaks of ~1% of events
MERGE_DEPTH = 0.8      # two peaks with a dip shallower than this are one peak
MIN_PEAK_MASS = 0.01   # a peak must hold at least 1% of the events (rarer populations need explicit thresholds)


def bandwidth(w):
    """KDE bandwidth in data units: half the robust Silverman width, but at
    least 1.5% of the central data range. Silverman alone over-smooths
    multimodal channels (their sd includes the gap between modes); a fixed
    fraction of the sd under-smooths a single tight population."""
    q = np.quantile(w, [0.005, 0.25, 0.75, 0.995])
    sd = min(np.std(w), (q[2] - q[1]) / 1.349) or np.std(w) or 1.0
    silverman = 0.9 * sd * len(w) ** -0.2
    return max(0.5 * silverman, 0.015 * (q[3] - q[0]), 1e-9)


def kde_curve(v, seed=0):
    """Return (grid, density, floor_frac, ceil_frac) with pile-ups at min/max left out."""
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 10:
        return None
    vmin, vmax = v.min(), v.max()
    floor = v <= vmin
    ceil = v >= vmax
    w = v[~floor & ~ceil]
    if len(w) < 10 or np.ptp(w) == 0:
        return np.array([vmin]), np.array([1.0]), float(floor.mean()), float(ceil.mean())
    if len(w) > MAX_KDE_EVENTS:
        w = np.random.default_rng(seed).choice(w, MAX_KDE_EVENTS, replace=False)
    h = bandwidth(w)
    g = np.linspace(w.min(), w.max(), GRID)
    d = gaussian_kde(w, bw_method=h / np.std(w))(g)
    return g, d, float(floor.mean()), float(ceil.mean())


def _peaks(g, d, v):
    """Peak indices after merging shallow dips and dropping peaks holding <1% of events."""
    s = np.sqrt(d)
    pk, _ = find_peaks(np.r_[0, s, 0], prominence=s.max() * MIN_PROMINENCE)
    pk = list(pk - 1)
    changed = True
    while changed and len(pk) > 1:
        changed = False
        for k in range(len(pk) - 1):
            a, b = pk[k], pk[k + 1]
            i = a + int(np.argmin(d[a:b + 1]))
            if d[i] / min(d[a], d[b]) > MERGE_DEPTH:
                pk.pop(k if d[a] < d[b] else k + 1)
                changed = True
                break
        if changed:
            continue
        cuts = [g[0] - 1] + [g[a + int(np.argmin(d[a:b + 1]))] for a, b in zip(pk[:-1], pk[1:])] + [g[-1] + 1]
        mass = [((v > lo) & (v <= hi)).mean() for lo, hi in zip(cuts[:-1], cuts[1:])]
        k = int(np.argmin(mass))
        if mass[k] < MIN_PEAK_MASS:
            pk.pop(k)
            changed = True
    return np.array(pk, dtype=int)


def describe(v, seed=0):
    """Peaks, valleys and tail fall-off points of one channel within one population."""
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    out = {"n": int(len(v))}
    if len(v) < 10:
        out["note"] = "too few events to describe"
        out["peaks"], out["valleys"] = [], []
        return out
    q = np.quantile(v, [0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99])
    out["quantiles"] = dict(zip(["p1", "p5", "p25", "p50", "p75", "p95", "p99"], _r(q)))
    out["min"], out["max"] = _r(v.min()), _r(v.max())
    g, d, floor, ceil = kde_curve(v, seed=seed)
    out["pct_at_min"] = round(100 * floor, 1)
    out["pct_at_max"] = round(100 * ceil, 1)
    if len(g) == 1:
        out["note"] = "channel is constant apart from its minimum/maximum values"
        out["peaks"], out["valleys"] = [], []
        return out
    inner = v[(v > v.min()) & (v < v.max())]
    pk = _peaks(g, d, inner)
    out["peaks"] = [{"at": _r(g[i]), "height": round(float(d[i] / d.max()), 3)} for i in pk]
    valleys = []
    for a, b in zip(pk[:-1], pk[1:]):
        i = a + int(np.argmin(d[a:b + 1]))
        valleys.append({
            "at": _r(g[i]),
            "depth": round(float(d[i] / min(d[a], d[b])), 3),
            "pct_events_above": round(100 * float((v > g[i]).mean()), 1),
        })
    out["valleys"] = valleys
    if not valleys:
        out["note"] = "unimodal: no valley to split on"
    # right-hand fall-off of the tallest peak: where the density drops below
    # 25%, 10% and 2% of that peak's height
    main = int(pk[np.argmax(d[pk])]) if len(pk) else int(np.argmax(d))
    tail = {}
    for frac in (0.25, 0.10, 0.02):
        right = np.nonzero(d[main:] < frac * d[main])[0]
        if len(right):
            x = g[main + right[0]]
            tail[f"falls_below_{int(frac * 100)}pct"] = {
                "at": _r(x), "pct_events_above": round(100 * float((v > x).mean()), 1)}
    out["right_tail_of_main_peak"] = tail
    return out


def best_valley(v, lo=None, hi=None, seed=0):
    """The deepest valley between two peaks inside [lo, hi]; None if there is none."""
    d = describe(v, seed=seed)
    cands = [x for x in d.get("valleys", [])
             if (lo is None or x["at"] >= lo) and (hi is None or x["at"] <= hi)]
    if not cands:
        return None
    return min(cands, key=lambda x: x["depth"])


def density_at(v, x, seed=0):
    """Density at x relative to the height of the nearest density peak (0..1).

    Used by the verifier: near 1 means the threshold sits on top of a
    population (splitting it), near 0 means it is in a valley or far out in
    a tail.
    """
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    res = kde_curve(v, seed=seed)
    if res is None:
        return None
    g, d, *_ = res
    if len(g) == 1 or x < g[0] or x > g[-1]:
        return 0.0
    pk = _peaks(g, d, v[(v > v.min()) & (v < v.max())])
    if not len(pk):
        pk = np.array([int(np.argmax(d))])
    near = pk[np.argmin(np.abs(g[pk] - x))]
    return float(min(1.0, np.interp(x, g, d) / d[near]))


def _r(x):
    a = np.round(np.asarray(x, dtype=float), 1)
    return a.tolist() if a.ndim else float(a)
