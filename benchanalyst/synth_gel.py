"""Synthetic DNA gels with known band sizes per lane: PCR genotyping or restriction digests, with planted problems.

Migration. A fragment of L bp travels a fraction f(L) = 1 / (1 + exp((log10 L - X0) / W)) of the run (X0 =
log10(1200), W = 0.55): roughly log-linear in the middle, compressed for large fragments near the wells and for small
ones near the front, as on a real agarose gel. None of the fitting methods (PCHIP, Southern, log-linear) is exact for
it, so sizing errors are measured, not built in. Row = WELL_ROW + RUN_FRAC x height x f(L) + the lane's smile/tilt.

Bands. A Gaussian in the migration direction (sigma 2-3.5 px, broader for small fragments; primer dimers broader
still) times a flat-topped lane shape with soft edges (from synth_westernblot); amplitude proportional to the band's
mass (DNA stains such as ethidium or GelRed bind per base pair): ladder bands carry equal mass with the vendor's
reference bands brighter, PCR products a molar amount x their length. Wells glow at the top of every lane. Images
are 16-bit TIFFs with bright bands on a dark background (a UV transilluminator's raw export), or with
`inverted=True` dark bands on a light background, optionally 8-bit and/or JPEG.

Layouts:
  genotyping  lane 1 ladder, then the pups m1..mN, a WT control, a het control, a no-template control (water), and a
              second ladder in the last lane (two_ladders=True). Alleles: WT 300 bp, KO 450 bp by default.
  digest      lane 1 ladder, then clones c1..cN digested to the expected fragments (and the last lane a ladder).

Planted problems (`plant`):
  smile             the gel ran with a smile and a tilt: middle lanes run SMILE_PX lower, the right side TILT_PX lower
  ntc_contaminated  a faint WT band in the no-template control
  faint_lane        one pup's PCR barely worked (6% of the normal product)
  primer_dimer      a fuzzy ~45 bp primer-dimer band in every PCR lane, the no-template control included (normal)
  unequal_het       one het pup with the KO product at a quarter of the WT product (molar)
  saturated         one pup's band clipped at the ceiling
  unexpected        one pup with an extra 650 bp product
  wrong_control     the WT control lane is really a het
  partial_digest    (digest) one clone only partly cut: the uncut plasmid and a fragment pair stay
  wrong_clone       (digest) one clone with other fragments

Cassette border (`border`): a strip of the gel tray or cassette at the image side ('left', 'right' or 'both'), as
wide as `border_px` (default 0.75 x the lane pitch) and as tall as the image, brighter than the gel ('bright', the
fluorescent plastic of a UV tray) or darker ('dark', outside the gel) with a slow top-to-bottom gradient and no
bands. The lanes keep their positions; the truth records the border's columns.

Writes the image and experiment.md into DIR and the truth to DIR_truth.json next to it (outside DIR).

Usage: python -m benchanalyst.synth_gel --out DIR [--seed N] [--plant smile,ntc_contaminated]
"""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from .synth_westernblot import _lane_shape

X0, W_SIG = np.log10(1200), 0.55
WELL_ROW = 30.0
RUN_FRAC = 0.86
SMILE_PX, TILT_PX = 6.0, 5.0
LADDER_NAMES = {"thermo_generuler_1kb_plus": "GeneRuler 1 kb Plus DNA Ladder (Thermo Scientific, SM1331)",
                "thermo_generuler_100bp": "GeneRuler 100 bp DNA Ladder (Thermo Scientific, SM0241)",
                "thermo_generuler_100bp_plus": "GeneRuler 100 bp Plus DNA Ladder (Thermo Scientific, SM0321)",
                "thermo_generuler_1kb": "GeneRuler 1 kb DNA Ladder (Thermo Scientific, SM0311)",
                "thermo_generuler_50bp": "GeneRuler 50 bp DNA Ladder (Thermo Scientific, SM0371)",
                "invitrogen_1kb_plus": "1 Kb Plus DNA Ladder (Invitrogen, 10787018)"}

GENO_SHEET = """# PCR genotyping: Ifng knockout colony, litter 12

Tail DNA from {n} pups, PCR with a three-primer mix (common forward, WT reverse, KO reverse), run on a 2% agarose gel
(TAE, GelRed) and imaged on a gel documentation system ({imaging}).

Lanes (left to right): {lanes}.

Expected bands: WT allele {wt} bp, KO allele {ko} bp; heterozygotes show both. Lane {wtc} is a known wild type, lane
{hetc} a known heterozygote, lane {ntc} the no-template control (water).

Report the genotype of each lane in `genotypes.csv` with columns `lane,sample,genotype`, and say whether the controls
are clean.
"""

DIGEST_SHEET = """# Colony screen: restriction digest of minipreps

Plasmid DNA from {n} colonies digested with EcoRI and HindIII, run on a 1% agarose gel (TAE, SYBR Safe), imaged on a
gel documentation system ({imaging}).

Lanes (left to right): {lanes}.

A correct clone gives {frags} bp fragments (the {total} bp plasmid cut twice).

Report which clones are correct in `digest.csv`.
"""


def frac_run(bp):
    return 1.0 / (1.0 + np.exp((np.log10(np.asarray(bp, float)) - X0) / W_SIG))


def row_of(bp, height, shift=0.0):
    """True row of a fragment of bp base pairs (centre of its band) on a gel `height` px tall."""
    return WELL_ROW + RUN_FRAC * (height - WELL_ROW) * frac_run(bp) + shift


def _ladder_def(ladder_id):
    from .assays.gel import ladders
    return ladders()[ladder_id]


def make_gel(out_dir, seed=0, kind="genotyping", n_samples=10, plant=(), ladder="thermo_generuler_1kb_plus", two_ladders=True,
             inverted=False, bit8=False, jpeg=False, alleles=None, height=520, pitch=34.0, name="gel1",
             smile_px=None, tilt_px=None, noise=0.003, fragments=None, shear_px=0.0, border=None,
             border_kind="bright", border_px=None, border_level=None, border_gap=0):
    """shear_px: lanes drift sideways by this many px from the top to the bottom of the image (a rotated scan).
    fragments: (digest) the fragments of a correct clone (default 3000 + 1500 bp of a 4500 bp plasmid).
    border: None, 'left', 'right' or 'both' (a cassette/tray strip at that side; border_kind 'bright' or
    'dark', border_px wide, border_gap px from the image side, border_level its signal, default 0.25 bright /
    0.0 dark)."""
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plant = set(plant)
    alleles = alleles or {"WT": [300.0], "KO": [450.0]}
    lad = _ladder_def(ladder)
    lanes = [{"role": "ladder", "label": "ladder"}]
    good = [float(f) for f in (fragments or [3000.0, 1500.0])]
    if kind == "genotyping":
        genos = ["WT", "het", "KO"]
        picks = list(rng.permutation(genos)) + [str(rng.choice(genos)) for _ in range(max(0, n_samples - 3))]
        picks = picks[:n_samples]
        for i, gt in enumerate(picks, 1):
            lanes.append({"role": "sample", "label": f"m{i}", "genotype": gt})
        lanes.append({"role": "control", "label": "WT ctrl", "genotype": "WT", "expected": "WT"})
        lanes.append({"role": "control", "label": "het ctrl", "genotype": "het", "expected": "het"})
        lanes.append({"role": "ntc", "label": "NTC", "genotype": None})
    else:
        for i in range(1, n_samples + 1):
            lanes.append({"role": "sample", "label": f"c{i}", "fragments": list(good), "expected": list(good)})
    if two_ladders:
        lanes.append({"role": "ladder", "label": "ladder"})
    n = len(lanes)
    margin = 26.0
    w = int(2 * margin + n * pitch)
    h = int(height)
    centers = [margin + pitch * (k + 0.5) for k in range(n)]
    mid = (w - 1) / 2
    sm = SMILE_PX if smile_px is None else smile_px
    tl = TILT_PX if tilt_px is None else tilt_px
    if "smile" not in plant and smile_px is None:
        sm = 0.0
    if "smile" not in plant and tilt_px is None:
        tl = 0.0

    def shift(cx):
        u = (cx - mid) / (w / 2)
        return sm * (1 - u * u) + tl * u

    sample_idx = [i for i, ln in enumerate(lanes) if ln["role"] == "sample"]
    planted = {}
    if kind == "genotyping":
        het_lanes = [i for i in sample_idx if lanes[i]["genotype"] == "het"]
        if "unequal_het" in plant:
            if not het_lanes:
                i = sample_idx[1]
                lanes[i]["genotype"] = "het"
                het_lanes = [i]
            planted[het_lanes[0]] = "unequal_het"
        free = [i for i in sample_idx if i not in planted and i != sample_idx[0]]
        for p in ("faint_lane", "saturated", "unexpected"):
            if p in plant:
                i = int(rng.choice(free))
                free.remove(i)
                planted[i] = p
        if "wrong_control" in plant:
            wc = next(i for i, ln in enumerate(lanes) if ln.get("expected") == "WT")
            lanes[wc]["genotype"] = "het"
            planted[wc] = "wrong_control"
        if "ntc_contaminated" in plant:
            planted[next(i for i, ln in enumerate(lanes) if ln["role"] == "ntc")] = "ntc_contaminated"
    else:
        free = list(sample_idx[1:])
        for p in ("partial_digest", "wrong_clone"):
            if p in plant:
                i = int(rng.choice(free))
                free.remove(i)
                planted[i] = p
    # bands: (lane index, size bp, mass, sigma)
    bands = []
    ref = set(lad.get("reference_bp") or [])
    for i, ln in enumerate(lanes):
        if ln["role"] == "ladder":
            for s in lad["sizes_bp"]:
                bands.append((i, float(s), 0.9 * (2.2 if s in ref else 1.0), "ladder"))
            continue
        if kind == "genotyping":
            gt = ln.get("genotype")
            unit = 1.0                                   # molar amount of product per allele copy (a.u.)
            prods = []
            if gt in ("WT", "het"):
                prods += [(s, unit * (1.0 if gt == "WT" else 0.5)) for s in alleles["WT"]]
            if gt in ("KO", "het"):
                prods += [(s, unit * (1.0 if gt == "KO" else 0.5)) for s in alleles["KO"]]
            p = planted.get(i)
            if p == "unequal_het":
                prods = [(s, 0.8) for s in alleles["WT"]] + [(s, 0.2) for s in alleles["KO"]]
            if p == "faint_lane":
                prods = [(s, m * 0.06) for s, m in prods]
            if p == "unexpected":
                prods.append((650.0, 0.6))
            if p == "ntc_contaminated":
                prods = [(s, 0.12) for s in alleles["WT"]]
            for s, mol in prods:
                bands.append((i, float(s), mol * s / 300.0, "product"))
            if "primer_dimer" in plant:
                bands.append((i, 45.0, 0.35, "primer_dimer"))
            if p == "saturated":
                bands.append((i, float(prods[0][0]), 9.0, "saturated"))
        else:
            frags = list(ln["fragments"])
            p = planted.get(i)
            if p == "wrong_clone":
                frags = [2700.0, 1800.0]
                ln["fragments"] = frags
            for s in frags:
                bands.append((i, s, 1.0 * s / 1500.0, "fragment"))
            if p == "partial_digest":
                bands.append((i, float(sum(good)), 0.8, "partial"))
    yy = np.arange(h)[:, None].astype(float)
    xs = np.arange(w, dtype=float)
    smooth = ndi.gaussian_filter(rng.standard_normal((h, w)), 18)
    smooth /= smooth.std() + 1e-12
    sig = 0.035 + 0.02 * xs[None, :] / w + 0.015 * yy / h + 0.004 * smooth
    truth_bands = []
    for i, s, mass, what in bands:
        cx = centers[i]
        f = float(frac_run(s))
        sigma = 4.5 if what == "primer_dimer" else 2.0 + 1.5 * f
        r = row_of(s, h, shift(cx))
        amp = 0.13 * mass / (sigma / 2.5)
        if what == "saturated":
            amp = 3.0
        sig = sig + amp * np.exp(-0.5 * ((yy - r) / sigma) ** 2) * _lane_shape(xs, cx, half_width=pitch * 0.36)[None, :]
        truth_bands.append({"lane": i + 1, "size_bp": s, "row": float(r), "kind": what, "mass": mass})
    for i, ln in enumerate(lanes):                     # wells glow; loaded lanes carry a faint smear
        cx = centers[i]
        shape = _lane_shape(xs, cx, half_width=pitch * 0.36)[None, :]
        sig = sig + 0.22 * np.exp(-0.5 * ((yy - (WELL_ROW - 8)) / 2.0) ** 2) * shape
        if ln["role"] != "ntc":
            sig = sig + 0.006 * np.exp(-((yy - WELL_ROW) / (0.6 * h)) ** 2) * (yy > WELL_ROW - 4) * shape
    border_cols = []
    if border:
        bw = float(border_px if border_px is not None else 0.75 * pitch)
        lvl = border_level if border_level is not None else (0.25 if border_kind == "bright" else 0.0)
        grad = 1.0 + 0.15 * (yy / h - 0.5) + 0.03 * smooth[:, :1]       # slow top-to-bottom change, no bands
        for side in (("left", "right") if border == "both" else (border,)):
            x0 = float(border_gap) if side == "left" else w - border_gap - bw
            x1 = x0 + bw
            # a flat strip with soft (1 px) edges, replacing the gel signal underneath
            m = np.clip(np.minimum(xs - x0 + 0.5, x1 - xs + 0.5), 0, 1)[None, :]
            sig = sig * (1 - m) + m * (lvl * grad if border_kind == "bright" else lvl + 0 * grad)
            border_cols.append({"side": side, "x0": x0, "x1": x1, "kind": border_kind})
    sig = sig + rng.normal(0, 1, (h, w)) * (noise + 0.004 * np.sqrt(np.clip(sig, 0, None)))
    if shear_px:                                       # a rotated scan: each row shifted sideways a little more
        for y in range(h):
            sig[y] = ndi.shift(sig[y], shear_px * y / h, order=1, mode="nearest")
    sig = np.clip(sig, 0, 1)
    if inverted:
        sig = 1 - sig
    ext = "jpg" if jpeg else ("png" if bit8 else "tif")
    path = out / f"{name}.{ext}"
    if bit8 or jpeg:
        img = np.round(255 * sig).astype(np.uint8)
        from PIL import Image
        Image.fromarray(img).save(path, **({"quality": 88} if jpeg else {}))
    else:
        import tifffile
        tifffile.imwrite(path, np.round(65535 * sig).astype(np.uint16))
    lane_txt = []
    for k, ln in enumerate(lanes, 1):
        if ln["role"] == "ladder":
            lane_txt.append(f"{k} = {LADDER_NAMES.get(ladder, lad['product'])}")
        elif ln["role"] == "ntc":
            lane_txt.append(f"{k} = no-template control (NTC)")
        else:
            lane_txt.append(f"{k} = {ln['label']}")
    imaging = ("dark bands on a light background, 8-bit" if inverted and (bit8 or jpeg) else
               "16-bit TIFF" if not (bit8 or jpeg) else "8-bit")
    if kind == "genotyping":
        idx = {ln.get("label"): k for k, ln in enumerate(lanes, 1)}
        sheet = GENO_SHEET.format(n=n_samples, imaging=imaging, lanes="; ".join(lane_txt),
                                  wt=", ".join(f"{s:g}" for s in alleles["WT"]),
                                  ko=", ".join(f"{s:g}" for s in alleles["KO"]),
                                  wtc=idx["WT ctrl"], hetc=idx["het ctrl"], ntc=idx["NTC"])
    else:
        sheet = DIGEST_SHEET.format(n=n_samples, imaging=imaging, lanes="; ".join(lane_txt),
                                    frags=" and ".join(f"{s:g}" for s in good), total=f"{sum(good):g}")
    (out / "experiment.md").write_text(sheet)
    truth = {"kind": kind, "file": path.name, "ladder": ladder, "height": h, "width": w, "centers": centers,
             "smile_px": sm, "tilt_px": tl, "alleles": alleles, "borders": border_cols,
             "lanes": [{"lane": k, **{kk: vv for kk, vv in ln.items()}, "planted": planted.get(k - 1, "")}
                       for k, ln in enumerate(lanes, 1)],
             "bands": truth_bands}
    truth_path(out).write_text(json.dumps(truth, indent=1))
    return truth


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--kind", default="genotyping", choices=["genotyping", "digest"])
    ap.add_argument("--samples", type=int, default=10)
    ap.add_argument("--plant", default="")
    ap.add_argument("--ladder", default="thermo_generuler_1kb_plus")
    ap.add_argument("--inverted", action="store_true")
    args = ap.parse_args()
    t = make_gel(args.out, args.seed, args.kind, args.samples, [p for p in args.plant.split(",") if p], args.ladder,
                 inverted=args.inverted)
    for ln in t["lanes"]:
        print(ln["lane"], ln["label"], ln.get("genotype") or ln.get("fragments") or "", ln["planted"])


if __name__ == "__main__":
    main()
