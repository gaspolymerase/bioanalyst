"""DNA gel sizing on real gels: the GelGenie quantitation ladder gels (Aquilina et al., Nat Commun 2025; Zenodo
10.5281/zenodo.14641949, CC BY 4.0). Every lane of these gels holds the same ladder, so the ladder lanes at the two
edges size the lanes between them, whose true band sizes are known.

Only the 15 gels with the Invitrogen 1 Kb Plus DNA Ladder (10787018, file names *_Thermo.tif) are used: its band list
is in BenchAnalyst's ladder table from the vendor's sheet. The NEB gels are left out (NEB's band list could not be
verified from the vendor; BenchAnalyst holds no sizes for it).

Per gel, with no parameter tuned on these images (module defaults; n_lanes not given):
  1. lanes from the column profile;
  2. every lane fitted alone as the ladder: recognised or not, bands matched of 18, leave-one-out RMS (%);
  3. the leftmost and rightmost recognised lanes as the two ladders; bands found and sized in every lane between them
     (primer-dimer cutoff off); each band's true size is its identity in that lane's own ladder alignment (step 2),
     so the error is the edge ladders' sizing error, not a nearest-size guess;
  4. the same with only the left ladder (no lane-dependent correction).

    cd project && PYTHONPATH=. .venv/bin/python eval/public_validation/gel_gelgenie.py     # ~2 min

Data: ~/Code/cs2680-scratch/public-gel/gelgenie-quantitation-ladder-gels/ (PV_GEL to move it); downloaded from
Zenodo when missing. Writes results/gel_gelgenie.csv (per band), results/gel_gelgenie_gels.csv (per gel) and
results/gel_gelgenie.json (summary).
"""

import json
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays.gel import GelSession  # noqa: E402

DATA = Path(os.environ.get("PV_GEL", "~/Code/cs2680-scratch/public-gel/gelgenie-quantitation-ladder-gels")).expanduser()
URL = "https://zenodo.org/api/records/14641949/files/quantitation_ladder_gels.zip/content"
LADDER = "invitrogen_1kb_plus"
OUT = HERE / "results"


def images():
    root = DATA / "extracted" / "quantitation_ladder_gels"
    if not root.exists():
        (DATA / "download").mkdir(parents=True, exist_ok=True)
        z = DATA / "download" / "quantitation_ladder_gels.zip"
        if not z.exists():
            urllib.request.urlretrieve(URL, z)
        with zipfile.ZipFile(z) as f:
            f.extractall(DATA / "extracted", [n for n in f.namelist() if "__MACOSX" not in n and "DS_Store" not in n])
    return sorted((p for sub in ("images", "val_images", "test_images") for p in (root / sub).glob("*_Thermo.tif")),
                  key=lambda p: int(p.stem.split("_")[0]))


def run_gel(path, tmp):
    s = GelSession(ArtifactStore(tmp))
    s.figures = False
    s.load([path])
    g = s.gel(path.stem)
    s.detect_lanes(g.name)
    lanes = [ln["lane"] for ln in g.lanes]
    per = {}
    for k in lanes:                                   # each lane as the ladder, alone
        s.roles[g.name] = {}
        s.ladder(g.name, [k], LADDER)
        e = s.ladders[g.name]["lanes"][k]
        per[k] = {"ok": e["ok"], "matched": len(e["match"]["pairs"]) if e["match"] else 0,
                  "rms_pct": e.get("rms_pct"), "pairs": [(p[1], p[0]) for p in e["match"]["pairs"]] if e["ok"] else [],
                  "peaks": e["peaks"]}
    ok = [k for k in lanes if per[k]["ok"]]
    # band identities for the truth: every recognised lane read against the best-matched one (as with several ladder
    # lanes in an analysis); the sizing below uses only the two edge lanes' rows
    if len(ok) >= 2:
        s.roles[g.name] = {}
        s.ladder(g.name, ok, LADDER)
        for k in ok:
            e = s.ladders[g.name]["lanes"][k]
            per[k]["consensus"] = [(p[1], p[0]) for p in e["match"]["pairs"]] if e["ok"] else []
            per[k]["transferred"] = bool(e["match"].get("transferred_from")) if e["ok"] else False
            per[k]["disagrees"] = bool(e.get("disagrees"))
        ok = [k for k in ok if not per[k]["disagrees"]]      # lanes that do not line up with the others are not used
    rows = []
    for mode in ("two ladders", "left ladder only"):
        if len(ok) < 3:
            break
        lad = [ok[0], ok[-1]] if mode == "two ladders" else [ok[0]]
        s.roles[g.name] = {}
        s.ladder(g.name, lad, LADDER)
        inner = [k for k in ok if ok[0] < k < ok[-1]]
        s.detect_bands(g.name, lanes=inner, primer_dimer_max_bp=0)
        for k in inner:
            truth = per[k].get("consensus") or per[k]["pairs"]
            for b in s.bands[g.name]["lanes"][k]["bands"]:
                hit = min(truth, key=lambda t: abs(t[0] - b["row"])) if truth else None
                if hit is None or abs(hit[0] - b["row"]) > 2.0:
                    rows.append({"gel": g.name, "mode": mode, "lane": k, "row": b["row"], "true_bp": None,
                                 "size_bp": b["size_bp"], "status": b["status"], "error_pct": None, "unc_pct": None,
                                 "flags": ",".join(b["flags"])})
                    continue
                err = 100 * (b["size_bp"] / hit[1] - 1) if b["status"] == "ok" else None
                rows.append({"gel": g.name, "mode": mode, "lane": k, "row": b["row"], "true_bp": hit[1],
                             "size_bp": b["size_bp"], "status": b["status"], "error_pct": err,
                             "unc_pct": 100 * b["size_unc_bp"] / b["size_bp"] if b["size_bp"] else None,
                             "flags": ",".join(b["flags"])})
    smile = (s.ladders[g.name].get("smile") or {}).get("max_row_difference_px") if len(ok) >= 3 else None
    gel_row = {"gel": g.name, "dtype": g.dtype, "lanes_found": len(lanes), "lanes_recognised": len(ok),
               "matched_median": float(np.median([per[k]["matched"] for k in ok])) if ok else 0,
               "lanes_realigned_by_another_lane": int(sum(per[k].get("transferred", False) for k in ok)),
               "loo_rms_median_pct": float(np.median([per[k]["rms_pct"] for k in ok if per[k]["rms_pct"] is not None]))
               if ok else None, "edge_ladder_row_difference_px": smile,
               "findings": sorted({f.code for f in s.findings})}
    return gel_row, rows


def summarize(df):
    out = {}
    for mode, d in df.groupby("mode"):
        e = d.dropna(subset=["error_pct"])
        a = e.error_pct.abs()
        out[mode] = {"bands_sized_with_truth": int(len(e)), "median_abs_error_pct": round(float(a.median()), 2),
                     "p90_abs_error_pct": round(float(a.quantile(0.9)), 2), "max_abs_error_pct": round(float(a.max()), 2),
                     "within_5pct": round(float((a <= 5).mean()), 3), "within_10pct": round(float((a <= 10).mean()), 3),
                     "covered_by_2u": round(float((a <= 2 * e.unc_pct).mean()), 3),
                     "out_of_range_bands": int((d.status != "ok").sum()),
                     "bands_with_no_ladder_identity": int(d.true_bp.isna().sum())}
        out[mode]["by_size"] = {f"{lo}-{hi} bp": round(float(e[(e.true_bp >= lo) & (e.true_bp < hi)].error_pct.abs().median()), 2)
                                for lo, hi in ((100, 500), (500, 1500), (1500, 5000), (5000, 16000))
                                if ((e.true_bp >= lo) & (e.true_bp < hi)).any()}
    return out


def main():
    OUT.mkdir(exist_ok=True)
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "gel_gelgenie_run"
    gels, bands = [], []
    for p in images():
        gr, rows = run_gel(p, tmp / p.stem)
        gels.append(gr)
        bands += rows
        print(gr, flush=True)
    df = pd.DataFrame(bands)
    df.to_csv(OUT / "gel_gelgenie.csv", index=False)
    pd.DataFrame(gels).to_csv(OUT / "gel_gelgenie_gels.csv", index=False)
    summ = {"gels": len(gels), "lanes_found": int(sum(g["lanes_found"] for g in gels)),
            "lanes_recognised": int(sum(g["lanes_recognised"] for g in gels)),
            "gels_8bit": int(sum(g["dtype"] == "uint8" for g in gels)), "sizing": summarize(df)}
    (OUT / "gel_gelgenie.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
