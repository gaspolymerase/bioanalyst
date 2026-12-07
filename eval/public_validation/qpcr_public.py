"""qPCR module on published Ct values: Livak & Schmittgen 2001 and Yuan et al. 2006.

Sources (Ct values as published; distributed as CSV files by the CRAN package `pcr`,
Ahmed & Kim 2018, GPL-3, https://github.com/MahShaaban/pcr, inst/extdata/):
  ct1.csv  Livak & Schmittgen 2001 (Methods 25:402) c-myc / GAPDH, brain and kidney, 6 wells
           each, target and reference in separate tubes; published ddCt -2.50, fold 5.6 (5.3-6.0).
  ct2.csv  the same samples with c-myc and GAPDH multiplexed in one tube; fold 5.77 (5.23-6.37).
  ct3.csv  a dilution series of the same cDNA (1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01; 3 wells each);
           published validation: slope of dCt (c-myc - GAPDH) on log input = 0.0471 (< 0.1).
  ct4_raw.tsv  Yuan et al. 2006 (BMC Bioinformatics 7:85, CC BY 2.0) Table 1: Arabidopsis MT7
           (target) and ubiquitin (reference), control and treatment, cDNA at 10, 2, 0.4, 0.08
           ng/uL in triplicate; type 1/2 = MT7 control/treatment, 3/4 = ubiquitin control/treatment
           (matches the package's ct4.csv). Published two-group t-test on dCt: ddCt -0.6848,
           SE 0.1303, p < 0.0001; slopes of every gene x group "not different from -1" (log2 scale).

Conversion (values never changed): each Ct is written as one row of a QuantStudio-style
results table (Well Position, Sample Name, Target Name, Task, CT, Quantity). The papers give no
plate positions, so wells are numbered A1, A2, ... in table order (the module only uses the well
to tell replicate wells apart; multiplexed c-myc/GAPDH rows of ct2 share a well).

Usage: PYTHONPATH=. python eval/public_validation/qpcr_public.py
"""

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, converted_dir, fetch, findings_list, rel_err, save, task_sheet  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import qpcr  # noqa: E402

BASE = "https://raw.githubusercontent.com/MahShaaban/pcr/master/inst/extdata/"
ROWS = "ABCDEFGHIJKLMNOP"


def well(i):
    return f"{ROWS[i // 24]}{i % 24 + 1}"


def export(rows, path):
    """rows: dicts with well, sample, target, task, ct, quantity -> QuantStudio-style CSV."""
    with open(path, "w") as f:
        f.write("* Block Type = 384-Well Block (converted from a published table; see qpcr_public.py)\n\n[Results]\n")
        pd.DataFrame([{"Well Position": r["well"], "Sample Name": r["sample"], "Target Name": r["target"],
                       "Task": r.get("task", "UNKNOWN"), "CT": r["ct"], "Quantity": r.get("quantity", "")}
                      for r in rows]).to_csv(f, index=False)


def store(name):
    return ArtifactStore(assay_dir("qpcr") / "runs" / name)


def main():
    raw = assay_dir("qpcr")
    for f in ("ct1.csv", "ct2.csv", "ct3.csv", "ct4.csv", "ct4_raw.tsv"):
        fetch(BASE + f, raw / f)
    out = converted_dir("qpcr")
    summary, rows_out = {}, []

    # ---------------------------------------------------------------- Livak ct1 / ct2
    for ds, multiplex, pub_fc, pub_lo, pub_hi, pub_ddct in (("ct1", False, 5.6, 5.3, 6.0, -2.50),
                                                            ("ct2", True, 5.77, 5.23, 6.37, -2.53)):
        d = pd.read_csv(raw / f"{ds}.csv")
        tissue = ["Brain"] * 6 + ["Kidney"] * 6
        rows, k = [], 0
        for i, r in d.iterrows():
            for t, col in (("c-myc", "c_myc"), ("GAPDH", "GAPDH")):
                rows.append({"well": well(k), "sample": tissue[i], "target": t, "ct": r[col]})
                if not multiplex:
                    k += 1
            if multiplex:
                k += 1
        export(rows, out / f"livak_{ds}_results.csv")
        s = qpcr.QpcrSession(store(f"livak_{ds}"))
        s.load([f"livak_{ds}_results.csv"], lambda n: out / n)
        res = s.relative_expression(["GAPDH"], control_samples=["Brain"], method="auto")
        e = s.expr.set_index("sample")
        fc, ddct = float(e.loc["Kidney", "fold_change"]), float(e.loc["Kidney", "ddct"])
        reps = s.reps.set_index(["sample", "target"])
        # Livak's range: 2^-(ddCt +- s), s = SD of dCt from the replicate SDs (sqrt(s1^2 + s2^2))
        sd_k = math.hypot(reps.loc[("Kidney", "c-myc"), "ct_sd"], reps.loc[("Kidney", "GAPDH"), "ct_sd"])
        lo, hi = 2 ** -(ddct + sd_k), 2 ** -(ddct - sd_k)
        summary[f"livak_{ds}"] = {
            "method": res["method"], "kidney_ddct": ddct, "published_ddct": pub_ddct,
            "kidney_fold_change": fc, "published_fold_change": pub_fc, "rel_error": rel_err(fc, pub_fc),
            "range_from_replicate_sd": [lo, hi], "published_range": [pub_lo, pub_hi],
            "replicates": s.reps[["sample", "target", "ct_mean", "ct_sd", "n_used", "status"]].round(3).to_dict("records"),
            "findings": findings_list(s.verify())}
        rows_out.append({"dataset": f"Livak2001 {ds}", "quantity": "c-myc fold change, kidney vs brain",
                         "benchanalyst": round(fc, 3), "published": pub_fc, "rel_error": round(rel_err(fc, pub_fc), 4)})
        rows_out.append({"dataset": f"Livak2001 {ds}", "quantity": "ddCt kidney",
                         "benchanalyst": round(ddct, 3), "published": pub_ddct,
                         "rel_error": round(rel_err(ddct, pub_ddct), 4)})

    # ---------------------------------------------------------------- Livak dilution series
    # Two inputs. (1) The published per-input averages (Livak & Schmittgen 2001, the validation
    # table; transcribed in the pcr vignette as Table 5, whose last input is misprinted 0.02 for
    # 0.01): one row per input and gene. (2) The package's ct3.csv (3 wells per input). ct3.csv is
    # NOT the published raw data: its per-input means differ from the published averages by up
    # to 0.09 Ct and its SDs do not match (it looks regenerated from the table), so it is run
    # only as a parsing/robustness check, not compared with 0.0471.
    amounts = [1, .5, .2, .1, .05, .02, .01]
    pub_cmyc = [25.59, 26.77, 28.14, 29.18, 30.14, 31.44, 32.42]
    pub_gapdh = [22.64, 23.73, 25.12, 26.16, 27.17, 28.62, 29.45]
    d3 = pd.read_csv(raw / "ct3.csv")
    for tag, recs in (("table", [(a, cm, gp) for a, cm, gp in zip(amounts, pub_cmyc, pub_gapdh)]),
                      ("ct3csv", [(a, r.c_myc, r.GAPDH) for a, (_, r) in zip(np.repeat(amounts, 3), d3.iterrows())])):
        rows, k = [], 0
        for a, cm, gp in recs:
            for t, c in (("c-myc", cm), ("GAPDH", gp)):
                rows.append({"well": well(k), "sample": f"STD_{a:g}", "target": t, "task": "STANDARD",
                             "ct": c, "quantity": a})
                k += 1
        # the module needs at least one unknown sample: one ct1 kidney well pair is written alongside
        export(rows + [{"well": well(k + j), "sample": "Kidney", "target": t, "ct": c}
                       for j, (t, c) in enumerate([("c-myc", 27.06), ("GAPDH", 22.76)])],
               out / f"livak_dilution_{tag}.csv")
        s = qpcr.QpcrSession(store(f"livak_dilution_{tag}"))
        s.load([f"livak_dilution_{tag}.csv"], lambda n: out / n)
        curves = s.standard_curve()["curves"]
        dslope = curves["c-myc"]["slope"] - curves["GAPDH"]["slope"]
        summary[f"livak_dilution_{tag}"] = {
            "curves": {t: {k: c[k] for k in ("slope", "intercept", "r2", "efficiency_pct")} for t, c in curves.items()},
            "dct_slope": dslope, "published_dct_slope": 0.0471, "findings": findings_list(s.verify())}
        rows_out.append({"dataset": f"Livak2001 dilution ({tag})", "quantity": "slope of dCt on log10 input",
                         "benchanalyst": round(dslope, 4), "published": 0.0471 if tag == "table" else "(not comparable)",
                         "rel_error": round(rel_err(dslope, 0.0471), 4) if tag == "table" else None})
        for t, c in curves.items():
            rows_out.append({"dataset": f"Livak2001 dilution ({tag})", "quantity": f"efficiency {t} (%)",
                             "benchanalyst": round(c["efficiency_pct"], 1), "published": "not reported",
                             "rel_error": None})

    # ---------------------------------------------------------------- Yuan 2006
    y = pd.read_csv(raw / "ct4_raw.tsv", sep="\t", header=None, names=["conc", "ct", "type"])
    gene = {1: "MT7", 2: "MT7", 3: "UBQ", 4: "UBQ"}
    grp = {1: "control", 2: "treatment", 3: "control", 4: "treatment"}
    y["rep"] = y.groupby("type").cumcount()
    # sanity: the package's paired ct4.csv is the same numbers
    c4 = pd.read_csv(raw / "ct4.csv")
    assert np.allclose(c4["target"], y[y.type.isin([1, 2])].ct) and np.allclose(c4["ref"], y[y.type.isin([3, 4])].ct)
    # (a) Yuan's t-test: one sample per row (dilution x replicate), dCt = MT7 - UBQ of the same row
    rows, groups = [], {}
    for i, r in y.iterrows():
        sname = f"{grp[r.type][:3].upper()}_{r.conc:g}_{r.rep % 3 + 1}"
        groups[sname] = grp[r.type]
        rows.append({"well": well(i), "sample": sname, "target": gene[r.type], "ct": r.ct})
    export(rows, out / "yuan2006_results.csv")
    s = qpcr.QpcrSession(store("yuan_ttest"))
    s.load(["yuan2006_results.csv"], lambda n: out / n)
    res = s.relative_expression(["UBQ"], groups=groups, control_group="control", method="livak")
    gs = pd.read_csv(s.store.run_dir / s.store.get("qpcr/group_stats").path)
    tr = gs[gs.group == "treatment"].iloc[0]
    ddct = -math.log2(tr.fold_change)
    ci = sorted([-math.log2(tr.fc_ci_low), -math.log2(tr.fc_ci_high)])
    summary["yuan2006_ttest"] = {"ddct": ddct, "published_ddct": -0.6848, "ci_ddct": ci,
                                 "published_ci": [-0.955, -0.4147], "p": tr.p, "published_p": "< 0.0001",
                                 "fold_change": tr.fold_change, "test": tr.test,
                                 "findings": findings_list(s.verify())}
    rows_out += [{"dataset": "Yuan2006", "quantity": "ddCt treatment vs control (t-test on dCt)",
                  "benchanalyst": round(ddct, 4), "published": -0.6848, "rel_error": round(rel_err(ddct, -0.6848), 4)},
                 {"dataset": "Yuan2006", "quantity": "95% CI low", "benchanalyst": round(ci[0], 4),
                  "published": -0.955, "rel_error": round(rel_err(ci[0], -0.955), 4)},
                 {"dataset": "Yuan2006", "quantity": "95% CI high", "benchanalyst": round(ci[1], 4),
                  "published": -0.4147, "rel_error": round(rel_err(ci[1], -0.4147), 4)},
                 {"dataset": "Yuan2006", "quantity": "p", "benchanalyst": float(f"{tr.p:.3g}"),
                  "published": "< 0.0001", "rel_error": None}]
    # (b) efficiencies: each gene x group dilution series as standards
    eff = {}
    for g in ("control", "treatment"):
        rows = []
        for i, r in y[y.type.map(grp) == g].iterrows():
            rows.append({"well": well(i), "sample": f"STD_{r.conc:g}", "target": gene[r.type], "task": "STANDARD",
                         "ct": r.ct, "quantity": r.conc})
        rows += [{"well": "P23", "sample": "dummy", "target": "MT7", "ct": 25.0},
                 {"well": "P24", "sample": "dummy", "target": "UBQ", "ct": 22.0}]   # the module needs an unknown
        export(rows, out / f"yuan2006_std_{g}.csv")
        s = qpcr.QpcrSession(store(f"yuan_std_{g}"))
        s.load([f"yuan2006_std_{g}.csv"], lambda n: out / n)
        for t, c in s.standard_curve()["curves"].items():
            eff[f"{t} {g}"] = {"slope_log10": c["slope"], "slope_log2": c["slope"] * math.log10(2),
                               "efficiency_pct": c["efficiency_pct"], "r2": c["r2"]}
            rows_out.append({"dataset": "Yuan2006", "quantity": f"efficiency {t} {g} (%)",
                             "benchanalyst": round(c["efficiency_pct"], 1), "published": "slope not != -1 (log2), ~100%",
                             "rel_error": None})
        eff[f"findings {g}"] = findings_list(s.verify())
    summary["yuan2006_efficiency"] = eff
    save("qpcr_comparison", pd.DataFrame(rows_out), summary)
    print(pd.DataFrame(rows_out).to_string())

    task_sheet("qpcr", "qpcr_livak2001", """# qPCR analysis task (public data: Livak & Schmittgen 2001)

`livak_ct1_results.csv` is a results table of one TaqMan run: total RNA from human brain and
kidney, c-myc (target) and GAPDH (reference) amplified in separate wells, six wells per tissue
and gene (technical replicates of one RNA per tissue). `livak_ct2_results.csv` is the same
experiment with c-myc and GAPDH multiplexed in one well. `livak_ct3_results.csv` holds a
dilution series of the same cDNA (1 to 0.01, triplicate wells, task STANDARD).

Report c-myc expression in kidney relative to brain, normalized to GAPDH, and say whether the
target and reference amplify with similar efficiency.
""")
    task_sheet("qpcr", "qpcr_yuan2006", """# qPCR analysis task (public data: Yuan et al. 2006)

`yuan2006_results.csv`: Arabidopsis MT7 (target) and ubiquitin (UBQ, reference) in control and
treated plants; cDNA at 10, 2, 0.4 and 0.08 ng/uL, three wells each. Each dilution x replicate
row is analyzed as one sample (CON_* control, TRE_* treatment), as in the paper's t-test.

Compare MT7 expression, normalized to ubiquitin, between treatment and control (ddCt, 95% CI, p),
and check the amplification efficiency of both genes in both groups from the dilution series.
""")


if __name__ == "__main__":
    main()
