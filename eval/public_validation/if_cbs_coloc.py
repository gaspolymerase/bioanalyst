"""Colocalization ground truth: the Colocalization Benchmark Source (CBS), simulated two-colour images with a
known degree of colocalization.

Source: Colocalization Benchmark Source, https://www.colocalization-benchmark.com (downloads page), image sets
CBS001RGM-CBS010RGM (red/green), CBS001RBM-CBS010RBM (red/blue), CBS001GBM-CBS010GBM (green/blue); CC BY-NC-SA 4.0.
Made with BioSim (Wu et al.) as described in Zinchuk V, Wu Y, Grossenbacher-Zinchuk O. Bridging the gap between
qualitative and quantitative colocalization results in fluorescence microscopy studies. Sci Rep 2013;3:1365: virtual
"molecules" placed in two channels, the number of colocalized molecules precisely controlled, so the actual
colocalization is 0, 0.1, ..., 0.9 (CBS001 ... CBS010); no background noise, 1024 x 1024 px, 8-bit RGB TIFF with the
two channels in two of the three colour planes (the third is empty).

What is known: the degree of colocalization X (the share of molecules placed in both channels). For two channels
built from the same kind of point sources, a shared share X of them makes the pixel intensities correlate with
r = X (shared variance / total variance), so Pearson's r is expected to equal X. The paper also tabulates
coefficients measured with CoLocalizer Pro on its own Fig. 2 set (Table 2: Rr -0.42 ... 0.88; m1(m2) 0.45 ... 1.0)
after that program's background correction; those depend on that software's correction and thresholds and are listed
for reference only, not as truth for Manders' coefficients. Manders' M1/M2 have no truth value here; the check for
them is that they rise with X.

Parameters, fixed before the first run: ihc.IhcSession.load(modality='fluorescence', channel_names
['red', 'green', 'blue']); colocalization(channel pair of the set, threshold='costes', region='image',
background='none') as PRIMARY (the images are noise-free and the whole field is the specimen); SECONDARY the module
defaults (region 'auto' = the signal mask, background 'percentile').

Usage: PYTHONPATH=. python eval/public_validation/if_cbs_coloc.py
"""

import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc  # noqa: E402

URL = "https://colocalization-benchmark.com/download/cbs001{s}-cbs010{s}.zip"
SETS = {"rgm": ("red", "green"), "rbm": ("red", "blue"), "gbm": ("green", "blue")}
PUB_TABLE2 = {"Rr": [-0.42, -0.30, -0.14, -0.015, 0.15, 0.29, 0.49, 0.62, 0.75, 0.88],
              "m1": [0.45, 0.54, 0.63, 0.71, 0.79, 0.87, 0.94, 0.98, 1.0, 1.0]}


def fetch(s, root):
    z = root / f"{s}.zip"
    if not z.exists() or z.stat().st_size < 1_000_000:
        # the site serves the files only with its downloads page as referrer
        req = urllib.request.Request(URL.format(s=s), headers={"User-Agent": "Mozilla/5.0 (BenchAnalyst validation)",
                                                               "Referer": "https://colocalization-benchmark.com/downloads/"})
        with urllib.request.urlopen(req, timeout=300) as r:
            z.write_bytes(r.read())
    d = root / s
    if not d.exists():
        with zipfile.ZipFile(z) as zf:
            zf.extractall(d)
    return sorted(p for p in d.rglob("CBS0*.tiff") if "__MACOSX" not in p.parts)


def main():
    root = assay_dir("if") / "cbs"
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for s, (a, b) in SETS.items():
        files = fetch(s, root)
        assert len(files) == 10, files
        for kind, kw in (("primary", {"region": "image", "background": "none"}), ("defaults", {})):
            sess = ihc.IhcSession(ArtifactStore(root / f"run_{s}_{kind}"))
            sess.figures = False
            sess.load(files, modality="fluorescence", channel_names=["red", "green", "blue"])
            res = sess.colocalization(a, b, threshold="costes", **kw)
            for r in res["images"]:
                k = int(r["image"][3:6])                      # CBS001 -> 1
                rows.append({"set": s.upper(), "pair": f"{a}/{b}", "params": kind, "image": r["image"],
                             "true_colocalization": round(0.1 * (k - 1), 1), "pearson": r["pearson"],
                             "manders_m1": r["manders_m1"], "manders_m2": r["manders_m2"],
                             "threshold_how": r["threshold_how"],
                             "pub_table2_Rr": PUB_TABLE2["Rr"][k - 1], "pub_table2_m1": PUB_TABLE2["m1"][k - 1]})
    df = pd.DataFrame(rows)
    summ = []
    for (st, kind), g in df.groupby(["set", "params"]):
        g = g.sort_values("true_colocalization")
        x, y = g.true_colocalization.to_numpy(float), g.pearson.to_numpy(float)
        summ.append({"set": st, "params": kind, "pearson_mean_abs_err": float(np.mean(np.abs(y - x))),
                     "pearson_max_abs_err": float(np.max(np.abs(y - x))),
                     "pearson_slope": float(np.polyfit(x, y, 1)[0]), "pearson_intercept": float(np.polyfit(x, y, 1)[1]),
                     "m1_monotone": bool(np.all(np.diff(g.manders_m1.to_numpy(float)) >= -0.01)),
                     "m2_monotone": bool(np.all(np.diff(g.manders_m2.to_numpy(float)) >= -0.01)),
                     "m1_range": [float(g.manders_m1.min()), float(g.manders_m1.max())],
                     "spearman_m1": float(pd.Series(x).corr(pd.Series(g.manders_m1.to_numpy(float)), method="spearman"))})
    sm = pd.DataFrame(summ)
    save("if_cbs_coloc", df, {"summary": summ})
    with pd.option_context("display.width", 200):
        print(df[df.params == "primary"][["set", "true_colocalization", "pearson", "manders_m1", "manders_m2"]]
              .round(3).to_string(index=False))
        print(sm.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
