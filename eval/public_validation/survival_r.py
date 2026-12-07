"""Survival statistics (benchanalyst/assays/survival_stats.py, survival.py) against R's survival package on its bundled
data sets: lung (NCCTG advanced lung cancer, 228 patients), veteran (Veterans' Administration lung cancer trial, 137)
and aml (23). Run without the model, as the tools compute.

Data: the CRAN source of survival 3.8-13 (LGPL >= 2), https://cran.r-project.org/src/contrib/survival_3.8-13.tar.gz,
downloaded to ~/Code/cs2680-scratch/public-survival/; data/cancer.rda is read with the `rdata` package (no R needed).
The CSV copies the tests use (tests/data/survival/) are checked against it.

Reference values are R's own printed output, from the same tarball:
  tests/cancer.Rout.save           survfit(Surv(time, status) ~ ph.ecog, lung): summary at 13 times; medians
  tests/doublecolon.Rout.save      survdiff(... ~ sex + strata(inst), lung): observed events 111, 53
  inst/doc/survival.pdf            survfit ~ sex + ph.ecog (medians with CIs); coxph ~ age + sex + wt.loss (coefficients,
                                   SEs, CIs, LR/Wald/score tests, concordance) and its cox.zph; cox.zph on veteran with
                                   identity and log time; survdiff on aml
  inst/doc/concordance.pdf         veteran Cox concordance (3 models and a stratified one)
and, for lung by sex (not in the package's saved output), R's print as reproduced in Zabor's "Survival analysis in R"
tutorial (emilyzabor.com) and the task statement: log-rank chi-square 10.3; coef -0.531, HR 0.588; medians 270 (212-310)
and 426 (348-550).

Usage: PYTHONPATH=. python eval/public_validation/survival_r.py
"""

import math
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import fetch, save  # noqa: E402

from benchanalyst.assays import survival_stats as ss  # noqa: E402

URL = "https://cran.r-project.org/src/contrib/survival_3.8-13.tar.gz"
SCR = Path.home() / "Code" / "cs2680-scratch" / "public-survival"
TESTS = Path(__file__).resolve().parents[2] / "tests" / "data" / "survival"
ROWS = []


def row(data, quantity, ref, got, source, tol=None):
    if isinstance(ref, (int, float)) and isinstance(got, (int, float)) and not (isinstance(got, float) and math.isnan(got)):
        diff = got - ref
        ok = abs(diff) <= (tol if tol is not None else 0)
    else:
        diff = None
        ok = (ref is None and (got is None or (isinstance(got, float) and math.isnan(got)))) or ref == got
    ROWS.append({"data": data, "quantity": quantity, "R": ref, "BenchAnalyst": got, "difference": diff,
                 "agrees": bool(ok), "source": source})


def load():
    tgz = fetch(URL, SCR / "survival_3.8-13.tar.gz")
    rda = SCR / "extract" / "survival" / "data" / "cancer.rda"
    if not rda.exists():
        with tarfile.open(tgz) as t:
            t.extract("survival/data/cancer.rda", SCR / "extract", filter="data")
    import rdata
    d = rdata.read_rda(str(rda))
    out = {k: d[k] for k in ("lung", "veteran", "aml")}
    for k, df in out.items():                            # the tests' CSV copies are the same data
        csv = pd.read_csv(TESTS / f"{k}.csv")
        assert len(csv) == len(df) and list(csv.columns) == [str(c) for c in df.columns], k
        for col in csv.columns:
            a, b = df[col].reset_index(drop=True), csv[col]
            if pd.api.types.is_numeric_dtype(b):
                assert np.allclose(pd.to_numeric(a).to_numpy(float), b.to_numpy(float), equal_nan=True), (k, col)
            else:
                assert (a.astype(str).to_numpy() == b.astype(str).to_numpy()).all(), (k, col)
    return out


def main():
    d = load()
    lung = d["lung"].copy()
    lung["event"] = (lung["status"] == 2).astype(int)
    vet = d["veteran"].copy()
    vet["celltype"] = pd.Categorical(vet["celltype"].astype(str), categories=["squamous", "smallcell", "adeno", "large"])
    aml = d["aml"].copy()
    aml["x"] = aml["x"].astype(str)
    TUT = "Zabor tutorial / task statement"
    lr = ss.logrank(lung.time, lung.event, lung.sex)
    row("lung", "log-rank by sex, chi-square", 10.3, round(lr["chisq"], 1), TUT, 0)
    row("lung", "log-rank by sex, chi-square (unrounded)", None, lr["chisq"], "BenchAnalyst only")
    X, names, terms, _ = ss.design(lung, ["sex"])
    c = ss.cox(lung.time, lung.event, X, names)
    row("lung", "Cox ~ sex: coefficient", -0.531, round(c["coef"][0], 3), TUT, 0)
    row("lung", "Cox ~ sex: hazard ratio", 0.588, round(c["hr"][0], 3), TUT, 0)
    for s, want in ((1, (270, 212, 310)), (2, (426, 348, 550))):
        m = lung.sex == s
        got = ss.km_quantile(ss.km(lung.time[m], lung.event[m]))
        row("lung", f"KM median (95% CI), sex={s}", "%g (%g-%g)" % want, "%g (%g-%g)" % got, TUT)
    for e, want in ((1, (306, 268, 429)), (2, (199, 156, 288))):
        m = lung["ph.ecog"] == e
        got = ss.km_quantile(ss.km(lung.time[m], lung.event[m]))
        row("lung", f"KM median (95% CI), ph.ecog={e}", "%g (%g-%g)" % want, "%g (%g-%g)" % got, "cancer.Rout.save")
    # the 13-time Greenwood table for ph.ecog 0 (max abs difference at R's printed precision)
    sys.path.insert(0, str(TESTS.parents[1]))            # the printed tables, as tests/test_survival_reference.py has them
    from test_survival_reference import ECOG0, ECOG2  # noqa: E402
    for e, table in ((0, ECOG0), (2, ECOG2)):
        m = lung["ph.ecog"] == e
        cv = ss.km(lung.time[m], lung.event[m])
        got = ss.km_at(cv, lung.time[m], lung.event[m], [r[0] for r in table])
        worst = 0.0
        for g, (t, nr, ne, s, se, lo, hi) in zip(got, table):
            assert (g["n_risk"], g["n_event"]) == (nr, ne)
            worst = max(worst, abs(g["surv"] - s), abs(g["se"] - se), abs(g["lower"] - lo), abs(g["upper"] - hi))
        row("lung", f"summary(survfit) ph.ecog={e}: survival, std.err, 95% CI at 13 times (max |diff|)", 0.0,
            round(worst, 5), "cancer.Rout.save", 0.0005)
    fit2 = {(1, 0): (353, 303, 558), (1, 1): (239, 207, 363), (1, 2): (166, 105, 288), (1, 3): (118, None, None),
            (2, 0): (705, 350, None), (2, 1): (450, 345, 687), (2, 2): (239, 199, 444)}
    fmt = lambda t: " ".join("NA" if (x is None or (isinstance(x, float) and math.isnan(x))) else "%g" % x for x in t)
    for (s, e), want in fit2.items():
        sub = lung[(lung.sex == s) & (lung["ph.ecog"] == e)]
        row("lung", f"KM median, LCL, UCL: sex={s}, ph.ecog={e}", fmt(want), fmt(ss.km_quantile(ss.km(sub.time, sub.event))),
            "survival.pdf (fit2)")
    sub = lung.dropna(subset=["age", "sex", "wt.loss"])
    X, names, terms, _ = ss.design(sub, ["age", "sex", "wt.loss"])
    c = ss.cox(sub.time, sub.event, X, names)
    V = "survival.pdf (cfit1)"
    for nm, b, se in zip(names, [0.0200882, -0.5210319, 0.0007596], [0.0096644, 0.1743541, 0.0061934]):
        j = names.index(nm)
        row("lung", f"Cox age+sex+wt.loss: coef {nm}", b, round(c["coef"][j], 7), V, 5e-7)
        row("lung", f"Cox age+sex+wt.loss: se {nm}", se, round(c["se"][j], 7), V, 5e-7)
    for nm, lo, hi in zip(names, [1.0011, 0.4220, 0.9887], [1.0398, 0.8359, 1.0130]):
        j = names.index(nm)
        row("lung", f"Cox age+sex+wt.loss: HR 95% CI {nm}", f"{lo:.4f}-{hi:.4f}",
            f"{c['hr_low'][j]:.4f}-{c['hr_high'][j]:.4f}", V)
    for k, want in (("lrt", 14.67), ("wald", 13.98), ("score", 14.24)):
        row("lung", f"Cox age+sex+wt.loss: {k} test chi-square", want, round(c[k]["chisq"], 2), V, 0)
    row("lung", "Cox age+sex+wt.loss: concordance", 0.612, round(c["concordance"], 3), V, 0)
    z = ss.zph(sub.time, sub.event, X, c["coef"], terms, transform="km")
    for k, want in (("age", 0.5077), ("sex", 2.5489), ("wt.loss", 0.0144)):
        row("lung", f"cox.zph(cfit1) chisq {k}", want, round(z["terms"][k]["chisq"], 4), V, 0)
    row("lung", "cox.zph(cfit1) chisq GLOBAL", 3.0051, round(z["global"]["chisq"], 4), V, 0)
    Xv, nv, tv, _ = ss.design(vet, ["trt", "celltype", "karno"], reference={"celltype": "squamous"})
    cv = ss.cox(vet.time, vet.status, Xv, nv)
    for tr, want, nd in (("identity", {"trt": 0.00493, "celltype": 18.41391, "karno": 6.05160, "GLOBAL": 20.87086}, 5),
                         ("log", {"trt": 0.215, "celltype": 13.586, "karno": 10.079, "GLOBAL": 21.451}, 3)):
        zz = ss.zph(vet.time, vet.status, Xv, cv["coef"], tv, transform=tr)
        for k, v in want.items():
            got = zz["global"]["chisq"] if k == "GLOBAL" else zz["terms"][k]["chisq"]
            row("veteran", f"cox.zph(fit0, transform='{tr}') chisq {k}", v, round(got, nd), "survival.pdf (zp0, zp1)", 0)
    for covs, want in ((["karno", "age", "trt"], 0.7119), (["karno", "age", "trt", "celltype"], 0.7384),
                       (["karno", "age", "trt", "celltype", "prior"], 0.7359)):
        X2, n2, _, _ = ss.design(vet, covs, reference={"celltype": "squamous"})
        row("veteran", f"Cox concordance ~ {' + '.join(covs)}", want, round(ss.cox(vet.time, vet.status, X2, n2)["concordance"], 4),
            "concordance.pdf", 0)
    X3, n3, _, _ = ss.design(vet, ["karno", "age", "trt"])
    row("veteran", "Cox concordance ~ karno + age + trt + strata(celltype)", 0.6986,
        round(ss.cox(vet.time, vet.status, X3, n3, strata=vet["celltype"].astype(str))["concordance"], 4),
        "concordance.pdf", 0)
    for t in (1, 2):
        m = vet.trt == t
        row("veteran", f"KM median (95% CI), trt={t}", None, fmt(ss.km_quantile(ss.km(vet.time[m], vet.status[m]))),
            "no R printout at hand")
    la = ss.logrank(aml.time, aml.status, aml.x)
    row("aml", "log-rank by x, chi-square", 3.4, round(la["chisq"], 1), "survival.pdf", 0)
    for r, (o, e) in zip(la["groups"], ((7, 10.69), (11, 7.31))):
        row("aml", f"log-rank observed / expected, {r['group']}", f"{o} / {e:.2f}", f"{r['observed']:g} / {r['expected']:.2f}",
            "survival.pdf")
    s2 = lung.dropna(subset=["inst"])
    ls = ss.logrank(s2.time, s2.event, s2.sex, strata=s2.inst)
    row("lung", "stratified log-rank (strata inst): observed events by sex", "111, 53",
        ", ".join("%g" % r["observed"] for r in ls["groups"]), "doublecolon.Rout.save")
    row("lung", "stratified log-rank (strata inst): chi-square", None, round(ls["chisq"], 4), "BenchAnalyst only")
    df = pd.DataFrame(ROWS)
    save("survival_r", df, {"n": len(df), "compared": int(df["R"].notna().sum()),
                            "agree": int(df.loc[df["R"].notna(), "agrees"].sum()), "source": URL})
    with pd.option_context("display.width", 200, "display.max_colwidth", 70, "display.max_rows", 200):
        print(df[["data", "quantity", "R", "BenchAnalyst", "agrees"]].to_string(index=False))
    print(f"{int(df.loc[df['R'].notna(), 'agrees'].sum())} of {int(df['R'].notna().sum())} compared values agree")


if __name__ == "__main__":
    main()
