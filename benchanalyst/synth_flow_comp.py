"""Synthetic flow data with a known spillover matrix and populations that only separate in two dimensions.

Channels: FSC-A, SSC-A (scatter), FITC-A (CD4 FITC), PE-A (CD8 PE), on a linear 18-bit-like scale.

- debris near the origin of FSC/SSC;
- lymphocytes and monocytes lie side by side across the diagonal of FSC-A vs SSC-A, each elongated along the
  diagonal, so on FSC-A or SSC-A alone they overlap, but a polygon above/below the diagonal separates them;
- inside lymphocytes: CD4 single positives (FITC bright), CD8 single positives (PE bright) and double negatives;
  monocytes are CD4 dim.

The true (compensated) fluorescence is mixed with the spillover matrix S (rows: dye, columns: detector; default
FITC into PE 15%, PE into FITC 2%): stored = true @ S, and S is written to the $SPILLOVER keyword
("2,FITC-A,PE-A,1,0.02,0.15,1"), so compensating with the file's matrix recovers the truth.

    write_comp_fcs(path, events, spill=..., keyword="$SPILLOVER")
    synth_comp_sample(rng, n=6000, ...) -> (stored events, true events, labels)
    make_comp_dataset(out_dir, n_samples=3, seed=0, spills=None) -> {sample: {"labels", "true", "stored"}}
"""

from pathlib import Path

import flowio
import numpy as np

CHANNELS = ["FSC-A", "SSC-A", "FITC-A", "PE-A"]
STAINS = ["", "", "CD4 FITC", "CD8 PE"]
FLUOR = ["FITC-A", "PE-A"]
SPILL = [[1.0, 0.15], [0.02, 1.0]]          # FITC dye: 15% into PE-A; PE dye: 2% into FITC-A

# a polygon (FSC-A, SSC-A) holding the lymphocytes (above the diagonal), and one for the monocytes (below)
LYMPH_POLYGON = [[20000, 20000], [110000, 110000], [110000, 140000], [20000, 140000]]
MONO_POLYGON = [[20000, 20000], [110000, 110000], [140000, 110000], [140000, 20000]]

TASK = """# Compensation and 2-D gating test

Three FCS files (c1, c2, c3) of blood, acquired with a spillover matrix stored in the files.
Panel: FITC-A CD4 FITC, PE-A CD8 PE. FSC-A/SSC-A are scatter.

Lymphocytes and monocytes overlap on FSC-A and on SSC-A alone; separate them on FSC-A vs SSC-A.

Report the percentage of lymphocytes that are CD4+ for each sample in `summary.csv`
with columns `subject,pct_cd4_of_lymph`.
"""


def spill_keyword(channels, values):
    vals = np.asarray(values, float).ravel()
    return ",".join([str(len(channels)), *channels, *(f"{v:g}" for v in vals)])


def write_comp_fcs(path, events, spill=SPILL, keyword="$SPILLOVER", channels=CHANNELS, stains=STAINS,
                   spill_channels=FLUOR):
    meta = {"$CYT": "synthetic"}
    if spill is not None:
        meta[keyword] = spill_keyword(spill_channels, spill)
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, np.asarray(events, np.float32).flatten().tolist(), channel_names=list(channels),
                          opt_channel_names=list(stains), metadata_dict=meta)


def _diag_cluster(rng, n, center, sd_along=15000, sd_across=2500):
    """Points around `center`, elongated along the (1, 1) diagonal."""
    a = rng.normal(0, sd_along, n)
    b = rng.normal(0, sd_across, n)
    return np.column_stack([center[0] + (a + b) / np.sqrt(2), center[1] + (a - b) / np.sqrt(2)])


def synth_comp_sample(rng, n=6000, frac_debris=0.05, frac_mono=0.3, frac_cd4=0.4, frac_cd8=0.3, spill=SPILL):
    n_deb = int(n * frac_debris)
    n_mono = int(n * frac_mono)
    n_lym = n - n_deb - n_mono
    n4 = int(n_lym * frac_cd4)
    n8 = int(n_lym * frac_cd8)
    ndn = n_lym - n4 - n8
    neg = lambda k: rng.normal(0, 150, k)                      # noqa: E731
    bright = lambda k, m: np.exp(rng.normal(np.log(m), 0.35, k))  # noqa: E731
    deb = np.column_stack([rng.normal(12000, 3000, n_deb), rng.normal(8000, 3000, n_deb), neg(n_deb), neg(n_deb)])
    mono = np.column_stack([_diag_cluster(rng, n_mono, (68000, 52000)), bright(n_mono, 1500), neg(n_mono)])
    lym = _diag_cluster(rng, n_lym, (52000, 68000))
    fl = np.vstack([np.column_stack([bright(n4, 8000), neg(n4)]),
                    np.column_stack([neg(n8), bright(n8, 6000)]),
                    np.column_stack([neg(ndn), neg(ndn)])])
    lym = np.column_stack([lym, fl])
    true = np.vstack([deb, mono, lym])
    true[:, :2] = np.clip(true[:, :2], 0, 262143)
    lab = np.array(["debris"] * n_deb + ["mono"] * n_mono + ["CD4"] * n4 + ["CD8"] * n8 + ["DN"] * ndn)
    perm = rng.permutation(n)
    true, lab = true[perm], lab[perm]
    stored = true.copy()
    stored[:, 2:4] = true[:, 2:4] @ np.asarray(spill, float)
    return stored, true, lab


def make_comp_dataset(out_dir, n_samples=3, seed=0, spills=None, keyword="$SPILLOVER", n=6000, task=True):
    """Write c1.fcs ... with known spillover; spills: per-sample matrices (None in the list = no keyword)."""
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    truth = {}
    for i in range(n_samples):
        name = f"c{i + 1}"
        sp = SPILL if spills is None else spills[i]
        stored, true, lab = synth_comp_sample(rng, n=n, frac_cd4=0.3 + 0.1 * i, spill=sp if sp is not None else SPILL)
        write_comp_fcs(out / f"{name}.fcs", stored, spill=sp, keyword=keyword)
        truth[name] = {"labels": lab, "true": true, "stored": stored}
    if task:
        (out / "task.md").write_text(TASK)
    return truth
