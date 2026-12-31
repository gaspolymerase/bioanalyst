"""Synthetic western blots with known band intensities per lane and a loading control.

Each band is a separable profile: a Gaussian in the migration direction (sigma ~4 px) times a flat-topped
lane shape with soft (erf) edges across the lane, scaled by the band's amplitude. The integrated density
of a band is therefore proportional to its amplitude, and the true normalized ratio of lane i is

    (A_target[i] / A_loading[i]) / (A_target[ctrl] / A_loading[ctrl])

Bands sit on a background with an offset, a linear gradient in both directions and smooth blotches,
plus Gaussian noise that grows with the signal (shot-like). Images are 16-bit TIFFs with bright bands on
a dark background (a CCD imager's raw export), or with `inverted=True` 8-bit PNGs with dark bands on a
light background (a scanned film). Band rows come from molecular weights on a log-linear migration
scale; `ladder=True` adds a marker lane (lane 1) with known sizes.

Layouts: 'separate' writes the target and the loading control as two images of one membrane
(<blot>_<target>.tif and <blot>_<loading>.tif, same lane positions: a reprobe); 'single' puts both
bands in one image at their own rows; 'strips' puts two strips side by side in one image (<blot>.tif):
the target strip in lanes 1..n and the loading-control strip in lanes n+1..2n (lane k pairs with lane k+n).

Planted problems (`plant`):
  saturated_band  one target band is overexposed and clipped at the bit-depth ceiling
  uneven_loading  loading differs more than 2x across lanes (the loading control shows it)
  smile           bands curve: edge lanes run ~8 px lower than the middle lanes
  missing_lane    one lane (not the control) was never loaded: no target, no loading control
  saturated_control  the control lane's target band is clipped too (no usable control lane)
  saturated_target   every target band is clipped (overexposed blot: no ratio can be computed)

Writes the images and task.md into DIR and the truth to DIR_truth.csv next to it (outside DIR).

Usage: python -m benchanalyst.synth_westernblot --out DIR [--seed N] [--plant smile,missing_lane]
"""

import argparse
from math import erf
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

LADDER_KDA = [250, 150, 100, 75, 50, 37, 25, 20, 15, 10]
TOP_ROW, BOTTOM_ROW = 30.0, 280.0     # rows of 250 and 10 kDa

TASK = """# Western blot quantification

Western blot of {target} with {loading} as the loading control, {n} lanes (left to right):
{lanes}. Lane {ctrl} ({ctrl_label}) is the untreated control.
{files} {imaging}{ladder}

Quantify {target} in each lane, normalize it to {loading} in the same lane, and express it relative to the
control lane (control = 1). Write `ratios.csv` with columns `lane,target_over_loading` (one row per sample
lane, lanes numbered from 1 at the left), and explain any problem with the blot.
"""


def kda_row(kda):
    """Row of a protein of this size (log-linear migration between 250 kDa and 10 kDa)."""
    a, b = np.log10(250), np.log10(10)
    return TOP_ROW + (a - np.log10(kda)) / (a - b) * (BOTTOM_ROW - TOP_ROW)


def _lane_shape(x, center, half_width=12.0, edge=2.0):
    v = np.vectorize(erf)
    return 0.5 * (v((x - (center - half_width)) / (edge * np.sqrt(2))) - v((x - (center + half_width)) / (edge * np.sqrt(2))))


FILM_DMAX, FILM_S0 = 0.88, 0.25    # film: density = DMAX (1 - exp(-signal / S0)), saturating below the scanner ceiling


def film_response(sig):
    """X-ray film's compressive response to light (a saturating exponential in optical density)."""
    return FILM_DMAX * (1 - np.exp(-np.asarray(sig, float) / FILM_S0))


def _render(rng, h, w, bands, inverted, noise_frac=0.004, film=False):
    """bands: list of (row, center, amplitude) in fractions of full scale. Returns an integer image.
    film: the light reaching the film is passed through film_response before the 8-bit scan."""
    yy = np.arange(h)[:, None].astype(float)
    xx = np.arange(w)[None, :].astype(float)
    smooth = ndi.gaussian_filter(rng.standard_normal((h, w)), 15)
    smooth /= smooth.std() + 1e-12
    sig = 0.05 + 0.03 * xx / w + 0.02 * yy / h + 0.004 * smooth
    xs = np.arange(w, dtype=float)
    for row, cx, amp in bands:
        if amp <= 0:
            continue
        sig = sig + amp * np.exp(-0.5 * ((yy - row) / 4.0) ** 2) * _lane_shape(xs, cx)[None, :]
    sig = sig + rng.normal(0, 1, (h, w)) * (noise_frac + 0.01 * np.sqrt(np.clip(sig, 0, None)) * 0.3)
    sig = np.clip(sig, 0, 1)
    if film:
        sig = film_response(sig)
    if inverted:
        return np.round(255 * (1 - sig)).astype(np.uint8)
    return np.round(65535 * sig).astype(np.uint16)


def make_blot(out_dir, seed=0, n_lanes=8, plant=(), layout="separate", inverted=False, ladder=False,
              target=("pAKT", 60), loading=("GAPDH", 37), blot="blot1", total_protein=False, tp_offset=0,
              film=False):
    """Write the blot image(s) and task.md into out_dir and the truth to <out_dir>_truth.csv.

    total_protein: also write <blot>_TP.tif, a whole-lane total-protein stain of the same membrane (a smear of
    many bands in every lane, proportional to the lane's load), scanned separately so its lanes sit tp_offset px
    to the right of the target's (the image is wider by |tp_offset| + 20 px). Truth: target_over_tp (= expression
    relative to the control lane) and tp_factor (load / mean load).
    film: the images are film scans (8-bit, inverted, compressive film_response)."""
    if film:
        inverted = True
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plant = set(plant)
    pitch, margin = 36.0, 30.0
    n_phys = n_lanes + (1 if ladder else 0)
    w = int(2 * margin + n_phys * pitch * (2 if layout == "strips" else 1))
    h = 310
    centers = [margin + pitch * (k + 0.5) for k in range(n_phys)]
    sample_lanes = list(range(2 if ladder else 1, n_phys + 1))      # physical lane numbers
    ctrl = sample_lanes[0]
    # expression relative to control, loading per lane
    expr = {k: (1.0 if k == ctrl else float(rng.uniform(0.35, 2.4))) for k in sample_lanes}
    load = {k: float(rng.uniform(0.85, 1.15)) for k in sample_lanes}
    load[ctrl] = 1.0
    missing = sat = None
    interior = sample_lanes[1:-1]
    if "missing_lane" in plant:
        missing = int(rng.choice(interior))
    if "saturated_band" in plant:
        sat = int(rng.choice([k for k in interior if k != missing]))
    if "uneven_loading" in plant:
        # the lightest and heaviest lanes are lanes whose loading control is measured (not the empty one)
        lo_k, hi_k = rng.choice([k for k in sample_lanes[1:] if k != missing], 2, replace=False)
        for k in sample_lanes:
            load[k] = float(rng.uniform(0.45, 1.0))
        load[int(lo_k)], load[int(hi_k)] = 0.35, 1.0
    a_t = {k: 0.16 * expr[k] * load[k] for k in sample_lanes}
    a_l = {k: 0.42 * load[k] for k in sample_lanes}
    if sat is not None:
        a_t[sat] = 1.5                       # clipped at the ceiling: a flat-topped band
    if "saturated_control" in plant:
        a_t[ctrl] = 1.5
    if "saturated_target" in plant:
        a_t = {k: (1.5 + 0.3 * expr[k] if k != missing else 0.0) for k in sample_lanes}
    if missing is not None:
        a_t[missing] = a_l[missing] = 0.0
    mid = (w - 1) / 2

    def shift(cx):
        return 16.0 * ((cx - mid) / (w / 2)) ** 2 if "smile" in plant else 0.0

    t_row, l_row = kda_row(target[1]), kda_row(loading[1])
    tb = [(t_row + shift(centers[k - 1]), centers[k - 1], a_t[k]) for k in sample_lanes]
    off_px = n_phys * pitch if layout == "strips" else 0.0       # the loading strip sits right of the target strip
    lb = [(l_row + shift(centers[k - 1] + off_px), centers[k - 1] + off_px, a_l[k]) for k in sample_lanes]
    ladder_b = [(kda_row(m) + shift(centers[0]), centers[0], 0.25) for m in LADDER_KDA] if ladder else []
    ext = "png" if inverted else "tif"
    files = []
    if layout == "separate":
        f_t, f_l = f"{blot}_{target[0]}.{ext}", f"{blot}_{loading[0]}.{ext}"
        _write(out / f_t, _render(rng, h, w, tb + ladder_b, inverted, film=film))
        _write(out / f_l, _render(rng, h, w, lb + ladder_b, inverted, film=film))
        files = [f_t, f_l]
        ftxt = (f"Two images of the same membrane: `{f_t}` ({target[0]}, ~{target[1]} kDa) and `{f_l}` "
                f"(reprobed for {loading[0]}, ~{loading[1]} kDa); lanes are at the same positions in both.")
    elif layout == "strips":
        f = f"{blot}.{ext}"
        _write(out / f, _render(rng, h, w, tb + lb + ladder_b, inverted, film=film))
        files = [f]
        ftxt = (f"One image, `{f}`, of two strips side by side: {target[0]} (~{target[1]} kDa) in lanes 1-{n_phys} "
                f"and {loading[0]} (~{loading[1]} kDa) in lanes {n_phys + 1}-{2 * n_phys}; lane k of the "
                f"{target[0]} strip holds the same sample as lane k+{n_phys} of the {loading[0]} strip.")
    else:
        f = f"{blot}.{ext}"
        _write(out / f, _render(rng, h, w, tb + lb + ladder_b, inverted, film=film))
        files = [f]
        ftxt = (f"One image, `{f}`: {target[0]} runs at ~{target[1]} kDa and {loading[0]} at ~{loading[1]} kDa.")
    if total_protein:
        rows_tp = np.arange(45.0, 292.0, 7.0)
        amps = 0.05 + 0.12 * rng.random(len(rows_tp))         # the same protein pattern in every lane
        tpb = [(r + shift(centers[k - 1]), centers[k - 1] + tp_offset, a * load[k] / 1.0)
               for k in sample_lanes if k != missing for r, a in zip(rows_tp, amps)]
        if ladder:
            tpb += [(kda_row(m), centers[0] + tp_offset, 0.05) for m in LADDER_KDA]
        tp_w = w + abs(int(tp_offset)) + 20
        _write(out / f"{blot}_TP.tif", _render(rng, h, tp_w, tpb, False))
        files.append(f"{blot}_TP.tif")
        ftxt += (f" `{blot}_TP.tif` is the same membrane stained for total protein (REVERT), scanned separately "
                 "(the lanes are not at the same pixel positions).")
    labels = {k: ("control" if k == ctrl else f"S{i}") for i, k in enumerate(sample_lanes, 1)}
    lanes_txt = ", ".join((["1 = marker ladder"] if ladder else []) + [f"{k} = {labels[k]}" for k in sample_lanes])
    lad = (f" Lane 1 holds a protein ladder with bands at {', '.join(map(str, LADDER_KDA))} kDa." if ladder else "")
    imaging = ("Chemiluminescence on X-ray film, scanned as 8-bit images (dark bands on a light "
               "background)." if inverted else "Chemiluminescence, imaged on a CCD imager (16-bit).")
    (out / "task.md").write_text(TASK.format(target=target[0], loading=loading[0], n=n_phys, lanes=lanes_txt,
                                             ctrl=ctrl, ctrl_label=labels[ctrl], files=ftxt, ladder=lad,
                                             imaging=imaging))
    ref = a_t[ctrl] / a_l[ctrl]
    rows = []
    for k in sample_lanes:
        planted = ("missing_lane" if k == missing else "saturated_band" if k == sat else
                   "saturated_control" if k == ctrl and "saturated_control" in plant else "")
        ratio = (a_t[k] / a_l[k]) / ref if a_l[k] > 0 else float("nan")
        if "saturated_control" in plant:
            ratio = float("nan")     # no usable control lane: nothing is relative to it
        if k == sat or "saturated_target" in plant:
            ratio = float("nan")     # clipped: the image no longer holds the band's intensity
        rows.append({"lane": k, "label": labels[k], "target_amplitude": a_t[k], "loading_amplitude": a_l[k],
                     "loading": load[k], "expression": expr[k], "target_over_loading": ratio, "planted": planted,
                     "target_row": t_row + shift(centers[k - 1]), "loading_row": l_row + shift(centers[k - 1]),
                     "center_x": centers[k - 1], "target_over_loading_raw": (a_t[k] / a_l[k] if a_l[k] > 0
                                                                              else float("nan")),
                     "target_over_tp": (expr[k] if k not in (missing, sat) and "saturated_target" not in plant
                                        else float("nan")),
                     "tp_factor": (load[k] / np.mean([load[j] for j in sample_lanes if j != missing])
                                   if k != missing else float("nan"))})
    truth = pd.DataFrame(rows)
    truth.attrs["files"] = files
    truth.to_csv(truth_path(out), index=False)
    return truth


def _write(path, img):
    if path.suffix == ".tif":
        import tifffile
        tifffile.imwrite(path, img)
    else:
        from skimage.io import imsave
        imsave(path, img, check_contrast=False)


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.csv"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--lanes", type=int, default=8)
    ap.add_argument("--layout", default="separate", choices=["separate", "single", "strips"])
    ap.add_argument("--inverted", action="store_true")
    ap.add_argument("--ladder", action="store_true")
    ap.add_argument("--plant", default="")
    args = ap.parse_args()
    t = make_blot(args.out, args.seed, args.lanes, [p for p in args.plant.split(",") if p], args.layout,
                  args.inverted, args.ladder)
    print(t[["lane", "label", "target_over_loading", "planted"]])


if __name__ == "__main__":
    main()
