"""POST HOC (written after if_bbbc013_v2.py showed that flatfield='auto' declined to correct BBBC013): does a flat
field change the translocation Z' at all? Three versions of the primary readout (translocation('FKHR-GFP'), module
defaults, per-well median ratio):

  none        no correction (= the v2 primary, since 'auto' declined)
  estimated   flatfield='on': the module's own retrospective estimate forced on
  published   the CellProfiler illumination functions that come with the data (Bioimage/Ch1_IllumFunction.mat,
              Ch2_IllumFunction.mat, made by Bioimage_IllumCorr.cp: mean of all images, Gaussian 150 px), normalized to
              mean 1 and divided out the same way

Also: how similar the module's estimate is to the published functions (Pearson r over the field, corner/centre).
This is a diagnostic of the earlier explanation ("the gap to the published Z' is the missing flat field"), not a
tuned result.

Usage: PYTHONPATH=. python eval/public_validation/if_bbbc013_flatfield_posthoc.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.io as sio

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, save  # noqa: E402
from if_bbbc013_v2 import PATTERN, zprime_ihc  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc  # noqa: E402


def session(files, root, name, flatfield):
    s = ihc.IhcSession(ArtifactStore(root / f"run_posthoc_{name}"))
    s.figures = False
    s.load(files, channel_names=["FKHR-GFP", "DRAQ5"], modality="fluorescence", bit_depth=8,
           channel_pattern=PATTERN, flatfield=flatfield)
    return s


def main():
    root = assay_dir("if") / "bbbc013"
    files = sorted((root / "BBBC013_v1_images_bmp").glob("*.BMP"))
    pub = [sio.loadmat(root / "Bioimage" / f"Ch{k}_IllumFunction.mat")["Image"].astype(np.float32) for k in (1, 2)]
    pub = [p / p.mean() for p in pub]
    rows, out = [], {}
    for name in ("none", "estimated", "published"):
        s = session(files, root, name, {"none": "off", "estimated": "on", "published": "off"}[name])
        if name == "published":
            for img in s.images.values():
                s._set_flat(img, {0: pub[0], 1: pub[1]}, {0: 0.0, 1: 0.0})
            s.flatfield_decided = True          # keep these: do not let segment() re-decide (mode 'off' clears)
        s.qc()
        seg = s.segment(channel="DRAQ5")
        if name == "estimated":
            est = next(iter(s.images.values())).flat
            out["estimate_vs_published"] = {
                ch: {"pearson_r": float(np.corrcoef(est[i].ravel(), pub[i].ravel())[0, 1]),
                     "corner_to_centre_estimate": float(np.mean([est[i][0, 0], est[i][0, -1], est[i][-1, 0], est[i][-1, -1]])
                                                        / est[i][320, 320]),
                     "corner_to_centre_published": float(np.mean([pub[i][0, 0], pub[i][0, -1], pub[i][-1, 0], pub[i][-1, -1]])
                                                         / pub[i][320, 320])}
                for i, ch in enumerate(("fkhr-gfp", "draq5"))}
            out["estimated_flatfield"] = {k: v for k, v in (seg.get("flatfield") or {}).get("batches", [{}])[0].items()
                                          if k != "per_image"}
        ill = [s._illum_range(img)[0] for img in s.images.values()]
        s.translocation("FKHR-GFP")
        z = zprime_ihc(s, "FKHR-GFP")
        nuclei = sum(len(v["objects"]) for v in s.seg.values())
        rows.append({"flat_field": name, "zprime_wortmannin": z["wortmannin"], "zprime_LY294002": z["LY294002"],
                     "zprime_both": z["both"], "nuclei": nuclei,
                     "illumination_range_pct_median": float(np.median([v for v in ill if v is not None]))})
    tab = pd.DataFrame(rows)
    save("if_bbbc013_flatfield_posthoc", tab, out)
    print(tab.round(3).to_string(index=False))
    print(out)


if __name__ == "__main__":
    main()
