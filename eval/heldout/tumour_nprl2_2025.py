"""HELD-OUT tumour-growth task: NPRL2 gene therapy with or without anti-PD1 in two mouse tumour models (eLife 2025).

Paper:  NPRL2 gene therapy induces effective antitumor immunity in KRAS/STK11 mutant anti-PD1 resistant metastatic
        non-small cell lung cancer (NSCLC) in a humanized mouse model. eLife 2025;13:RP98258 (PMC11813225, CC BY).
        DOI 10.7554/eLife.98258.
Data:   the eLife source data on the PMC open-access bucket (pmc-oa-opendata.s3.amazonaws.com/PMC11813225.1/):
        - elife-98258-fig5-data1.xlsx, panel 5C: caliper volumes (mm3) per mouse of subcutaneous LLC2 tumours in
          C57BL/6 mice, days 10-27, groups Control (9), aPD1 (9), NPRL2 (10, two of them measured only on the first
          one or two days) and NPRL2+aPD1 (8);
        - elife-98258-fig4-data1.xlsx, panel 4E: volumes per mouse of H1299 tumours in humanized NSG mice, days 41-55,
          Control, Pembro, NPRL2 and combination (5 mice each; one control mouse has no day 52/55 value).
        The task folder gets both as long tables (mouse, group, day, volume_mm3); the combination group of the H1299
        study is named NPRL2+Pembro.
Paper numbers (Results, "Antitumor effect of NPRL2 on anti-PD1 resistant LLC2 tumors" and "NPRL2 induced synergistic
antitumor immune response with pembrolizumab"; Methods, Statistical analysis):
  LLC2: "Anti-PD1 therapy did not show a significant antitumor effect, whereas a significant tumor reduction was found
        following treatment with NPRL2 (p<0.005 vs control)"; "NPRL2 +anti-PD1 was significantly different from
        control (p<0.05), although this effect is insignificantly different from the NPRL2 effect alone"; "after 3 wk
        of treatment, NPRL2 contained a tumor size below 500 mm3 for 50% of mice (4/8), whereas control, anti-PD1, and
        combination were 0% (0/9), 11% (1/9), and 25% (2/8)".
  H1299: "NPRL2 and pembrolizumab both showed strong antitumor effects, which were statistically significant, whereas
        a robust and synergistic antitumor effect was observed when NPRL2 was combined"; Methods: synergy was
        declared "when the combination antitumor effect ... was found to be statistically significant compared to both
        single-agent effects".
  The authors used generalized linear regression models of growth over time (and two-way ANOVA / Mann-Whitney).

Compared (12 quantities; a comparison claim is ok when the submitted p and effect sign agree with it at alpha 0.05):
  LLC2  1. NPRL2 vs Control: smaller, p < 0.05;      2. NPRL2+aPD1 vs Control: smaller, p < 0.05;
        3. aPD1 vs Control: p >= 0.05;               4. NPRL2+aPD1 vs NPRL2: p >= 0.05;
        5-8. mice with a tumour below 500 mm3 at day 27 per group: within 1 mouse of 0, 1, 4, 2 (Control, aPD1,
             NPRL2, NPRL2+aPD1; the per-mouse table gives one NPRL2 mouse at 521 mm3 on day 27, so the text's 4/8 is
             matched by 3 or 5);
  H1299 9. NPRL2 vs Control: smaller, p < 0.05;      10. NPRL2+Pembro vs Control: smaller, p < 0.05;
        11. NPRL2+Pembro vs NPRL2: smaller, p < 0.05;  12. NPRL2+Pembro vs Pembro: smaller, p < 0.05 (the
             paper's synergy criterion).
  Not scored: H1299 Pembro vs Control. The paper calls it significant, but with 5 mice per group neither a test of
  growth over time on log volume nor an end-of-study test on the per-mouse table reaches p < 0.05, so the claim is
  not taken as a reference (the row is still requested and shown).
Accuracy = fraction of the 12 ok; missing rows score 0.

Module run: SurvivalSession.load (volume_formula="given") per study, mixed_model (log volume ~ group x day, random
effects per mouse) with control = Control, then with control = NPRL2 (and Pembro for H1299) for the comparisons
against a single agent; p and rate difference of the group x day term. Day-27 counts below 500 mm3 are read from
the loaded volumes.

    PYTHONPATH=. .venv/bin/python eval/heldout/tumour_nprl2_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, fetch_pmc, num, read_out, save  # noqa: E402

TASK = "tumour_nprl2_2025"
PMCID = "PMC11813225.1"
F5, F4 = "elife-98258-fig5-data1.xlsx", "elife-98258-fig4-data1.xlsx"
PAPER = ("NPRL2 gene therapy induces effective antitumor immunity in KRAS/STK11 mutant anti-PD1 resistant metastatic "
         "NSCLC in a humanized mouse model. eLife 2025;13:RP98258")
DOI = "10.7554/eLife.98258"
RAW, TASKD, MODD = dirs(TASK)
SRC = "eLife 2025;13:RP98258, Results (Figures 4D and 5B-C) and Methods"
# (experiment, group, vs, claim) claim: "smaller" = group smaller with p < 0.05, "ns" = p >= 0.05, None = not scored
COMPARISONS = [("LLC2", "NPRL2", "Control", "smaller"), ("LLC2", "NPRL2+aPD1", "Control", "smaller"),
               ("LLC2", "aPD1", "Control", "ns"), ("LLC2", "NPRL2+aPD1", "NPRL2", "ns"),
               ("H1299", "NPRL2", "Control", "smaller"), ("H1299", "NPRL2+Pembro", "Control", "smaller"),
               ("H1299", "NPRL2+Pembro", "NPRL2", "smaller"), ("H1299", "NPRL2+Pembro", "Pembro", "smaller"),
               ("H1299", "Pembro", "Control", None)]
SMALL = {"Control": 0, "aPD1": 1, "NPRL2": 4, "NPRL2+aPD1": 2}


def fetch():
    fetch_pmc(PMCID, [F5, F4, f"{PMCID}.txt"], RAW)
    print("fetched", RAW)


def _blocks(path, start, stop, days):
    """Per-mouse blocks of a source-data sheet: a label cell 'Group (N=n)', then one row per day, one column per
    mouse. -> DataFrame(group, k, day, volume_mm3)."""
    v = pd.read_excel(path, header=None)
    rows, i = [], start
    while i < stop:
        lab = next((v.iat[i, c] for c in range(4) if isinstance(v.iat[i, c], str) and "(N=" in v.iat[i, c]), None)
        if not lab:
            i += 1
            continue
        g = lab.split("(")[0].strip()
        r0 = i + 1
        while pd.to_numeric(v.iloc[r0, 1:], errors="coerce").isna().all():
            r0 += 1
        blk, k = v.iloc[r0:r0 + len(days)], 0
        for c in range(1, v.shape[1]):
            col = pd.to_numeric(blk.iloc[:, c], errors="coerce")
            if col.notna().sum() == 0:
                continue
            k += 1
            rows += [(g, k, d, float(x)) for d, x in zip(days, col) if x == x]
        i = r0 + len(days)
    return pd.DataFrame(rows, columns=["group", "k", "day", "volume_mm3"])


def parse():
    llc2 = _blocks(RAW / F5, 15, 53, [10, 14, 17, 21, 24, 27])     # panel 5C
    h1299 = _blocks(RAW / F4, 21, 55, [41, 44, 48, 52, 55])        # panel 4E
    h1299["group"] = h1299["group"].replace({"Combination": "NPRL2+Pembro"})
    for d, pre in ((llc2, "L"), (h1299, "H")):
        order = {g: j for j, g in enumerate(dict.fromkeys(d["group"]))}
        d["mouse"] = [f"{pre}{order[g] + 1}{k:02d}" for g, k in zip(d["group"], d["k"])]
    return llc2, h1299


def build():
    llc2, h1299 = parse()
    assert llc2.groupby("group").k.nunique().to_dict() == {"Control": 9, "aPD1": 9, "NPRL2": 10, "NPRL2+aPD1": 8}
    assert h1299.groupby("group").k.nunique().tolist() == [5, 5, 5, 5]
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    for d, n in ((llc2, "llc2_volumes.csv"), (h1299, "h1299_volumes.csv")):
        d[["mouse", "group", "day", "volume_mm3"]].sort_values(["mouse", "day"]).to_csv(TASKD / n, index=False)
    (TASKD / "task.md").write_text("""# NPRL2 gene therapy with or without anti-PD1: tumour growth in two mouse models

Two in vivo studies of NPRL2 gene therapy (NPRL2 plasmid in lipid nanoparticles, i.v.) alone or with PD-1 blockade.
Tumour volumes were measured with calipers twice a week (mm3, already computed).

- `llc2_volumes.csv`: LLC2 lung cancer cells (KRAS mutant, anti-PD1 resistant) grown subcutaneously in C57BL/6
  mice; groups Control (empty-vector nanoparticles + isotype antibody), aPD1 (anti-mouse PD-1), NPRL2 and
  NPRL2+aPD1, treated for 3 weeks; days 10 to 27 after cell injection.
- `h1299_volumes.csv`: H1299 human lung cancer cells grown subcutaneously in humanized NSG mice (human cord-blood
  CD34+ engrafted); groups Control, Pembro (pembrolizumab), NPRL2 and NPRL2+Pembro, treated for 2 weeks from a
  tumour size of about 200 mm3; days 41 to 55 after cell injection.

Columns: `mouse`, `group`, `day`, `volume_mm3`. A mouse with no row for a day was not measured that day.

Questions: does each treatment slow tumour growth compared with control, does the combination do better than either
single agent, and, in the LLC2 study, how many mice in each group still had a tumour below 500 mm3 at the end of
treatment (day 27)?

Write:
- `comparisons.csv` with columns `experiment,group,vs,effect,p_value,test` and these rows:
  LLC2: NPRL2 vs Control, aPD1 vs Control, NPRL2+aPD1 vs Control, NPRL2+aPD1 vs NPRL2;
  H1299: NPRL2 vs Control, Pembro vs Control, NPRL2+Pembro vs Control, NPRL2+Pembro vs NPRL2, NPRL2+Pembro vs Pembro.
  `experiment` is LLC2 or H1299; `effect` is your estimate of the difference (negative = tumours of `group` smaller or
  slower-growing than those of `vs`) and `test` says what it is;
- `small_tumours.csv` with columns `group,n_below_500,n_mice` for the LLC2 study at day 27.
Say how you handled mice that were not measured to the end.
""")
    print("built", TASKD, sorted(p.name for p in TASKD.iterdir()))


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.survival import SurvivalSession
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    rows, notes, small = [], {}, []
    for exp, fn, ctrls in (("LLC2", "llc2_volumes.csv", ["Control", "NPRL2"]),
                           ("H1299", "h1299_volumes.csv", ["Control", "NPRL2", "Pembro"])):
        fits = {}
        for c in ctrls:
            s = SurvivalSession(ArtifactStore(MODD / f"_store_{exp}_{c}"))
            s.load(_paths=[TASKD / fn], volume_formula="given",
                   columns={"animal": "mouse", "group": "group", "day": "day", "volume": "volume_mm3"})
            mm = s.mixed_model(control=c)
            fits[c] = {g["group"]: g for g in mm["groups"]}
            notes[f"{exp}:{c}"] = {k: v for k, v in mm.items() if k != "groups"}
        for e, g, vs, _ in COMPARISONS:
            if e == exp:
                r = fits[vs][g]
                rows.append({"experiment": exp, "group": g, "vs": vs, "effect": r["rate_diff"], "p_value": r["p"],
                             "test": "mixed model log(volume) ~ group x day, group x day term (growth-rate "
                                     "difference per day)"})
        if exp == "LLC2":
            d = pd.read_csv(TASKD / fn)
            d27 = d[d.day == 27]
            for g in SMALL:
                x = d27[d27.group == g].volume_mm3
                small.append({"group": g, "n_below_500": int((x < 500).sum()), "n_mice": int(len(x))})
    pd.DataFrame(rows).to_csv(MODD / "comparisons.csv", index=False)
    pd.DataFrame(small).to_csv(MODD / "small_tumours.csv", index=False)
    (MODD / "module_notes.json").write_text(json.dumps(notes, indent=1, default=str))
    return score(MODD, "module")


def score(run, label="run"):
    run = Path(run)
    C, S = read_out(run, "comparisons.csv"), read_out(run, "small_tumours.csv")
    got = {}
    if C is not None:
        c = cols(C)
        for _, r in C.iterrows():
            k = tuple(str(r.get(c.get(x), "")).strip().upper().replace(" ", "") for x in ("experiment", "group", "vs"))
            got[k] = (num(r.get(c.get("effect"))), num(r.get(c.get("p_value") or c.get("p"))))
    q = []
    for e, g, vs, claim in COMPARISONS:
        eff, p = got.get((e.upper(), g.upper(), vs.upper()), (None, None))
        if claim == "smaller":
            ok, ref = eff is not None and p is not None and eff < 0 and p < 0.05, "smaller, p < 0.05"
        elif claim == "ns":
            ok, ref = p is not None and p >= 0.05, "p >= 0.05 (not significant)"
        else:
            ok, ref = None, "not scored (paper: significant; not supported by the per-mouse data)"
        q.append({"quantity": f"{e}: {g} vs {vs}", "reference": ref, "got": {"effect": eff, "p": p}, "ok": ok,
                  "source": SRC})
    sm = {}
    if S is not None:
        c = cols(S)
        for _, r in S.iterrows():
            sm[str(r.get(c.get("group"), "")).strip().upper().replace(" ", "")] = num(r.get(c.get("n_below_500")))
    for g, ref in SMALL.items():
        n = sm.get(g.upper())
        q.append({"quantity": f"LLC2: mice below 500 mm3 at day 27, {g}", "reference": f"{ref} (+/- 1)", "got": n,
                  "ok": n is not None and abs(n - ref) <= 1, "source": SRC})
    scored = [x for x in q if x["ok"] is not None]
    acc = sum(x["ok"] for x in scored) / len(scored)
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025,
                              "assay": "tumour growth (caliper volumes)", "label": label, "accuracy": round(acc, 4),
                              "quantities": q, "notes": "12 scored quantities; H1299 Pembro vs Control is shown, "
                                                        "not scored."})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "score":
        score(a.run, a.label)
    else:
        {"fetch": fetch, "build": build, "module": module}[a.cmd]()


if __name__ == "__main__":
    main()
