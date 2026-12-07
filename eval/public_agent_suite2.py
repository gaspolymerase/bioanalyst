"""The agent on public real data, second suite (2026-12-05): the 7 tasks of eval/public_agent_suite.py (tier 2, sheets and
scorers reused unchanged) plus 7 assays that so far had module-only evidence (tier 3): survival, multiplex, DNA gel,
bulk RNA-seq, proteomics, 3-D z-stacks and calcium imaging. Each new task has an experiment sheet with exact output
files (no expected values in it) and a scorer against the published, vendor or truth values, with the module-only
number beside it. The same task folders and scorers serve Claude Code (eval/chain_cc_public.sh), so both arms are
scored identically. See eval/PUBLIC-AGENT-2.md.

    .venv/bin/python eval/public_agent_suite2.py build          # task folders (data + task.md), no answers
    .venv/bin/python eval/public_agent_suite2.py selfcheck      # module-only fake runs of the 7 new tasks, scored
    source deploy/cluster_env.sh
    .venv/bin/python eval/public_agent_suite2.py run [--only a,b] [--seeds 1001,1002,1003] [--jobs 3]
    .venv/bin/python eval/public_agent_suite2.py score [--arm ba=DIR --arm cc=DIR]

Runs use BENCH_ROOT's code (default the frozen ~/Code/cs2680-eval-v1.8-rc1/project): its .venv/bin/benchanalyst, its root
first on PYTHONPATH, batch mode, BENCHANALYST_SEED=<seed>, temperature 0.7, top_p 0.8, 100-minute limit.
Layout: SCR/tasks/<task>/, SCR/runs/ba/<task>/s<seed>/, SCR/runs/cc/<task>/r<k>/ (SCR = ~/Code/cs2680-scratch/
public-agent-v18 or PA2_SCRATCH); scores in eval/results/2026-12-05-public-agent-v18/ (local, not committed).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PV = ROOT / "eval" / "public_validation"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PV))
sys.path.insert(0, str(ROOT / "eval"))

import public_agent_suite as P1  # noqa: E402  (tier-2 sheets, scorers, helpers)
from public_agent_suite import _kv, _num, _read, _rel, run_facts  # noqa: E402

HOME = Path.home()
DEMO = HOME / "Code" / "cs2680-scratch" / "demo-real"
PVS = HOME / "Code" / "cs2680-scratch" / "public-validation"
SCR = Path(os.environ.get("PA2_SCRATCH", HOME / "Code" / "cs2680-scratch" / "public-agent-v18"))
TASKS = SCR / "tasks"
REF = SCR / "ref"                                          # cached references (truth tables, module sets)
OUT = ROOT / "eval" / "results" / "2026-12-05-public-agent-v18"
BENCH_ROOT = Path(os.environ.get("BENCH_ROOT", HOME / "Code" / "cs2680-eval-v1.8-rc1" / "project"))
TIMEOUT_MIN = 100

VOXEL_UM = 0.123806
STACKS = {"dispersed_01": ("c00", "0000"), "dispersed_02": ("c00", "0001"), "dispersed_03": ("c00", "0002"),
          "clustered_01": ("c50", "0000"), "clustered_02": ("c50", "0001"), "clustered_03": ("c50", "0002")}
GEL_FILE = "gel_0_Thermo.tif"

# ------------------------------------------------------------------------------------------------ new sheets
NEW = {
    "survival_lung": ("""# Survival analysis task (advanced lung cancer, women vs men)

`lung.csv`: 228 patients with advanced lung cancer from the North Central Cancer Treatment Group (NCCTG), one row per
patient. Columns: inst (institution code), time (survival time in days), status (1 = censored, 2 = dead), age (years),
sex (1 = male, 2 = female), ph.ecog (ECOG performance score by the physician, 0 = good to 5 = dead), ph.karno and
pat.karno (Karnofsky score by physician and patient), meal.cal (calories at meals), wt.loss (weight loss in the last six
months, pounds). Some covariates are missing.

Compare survival between women and men (men are the reference group): Kaplan-Meier median survival per sex with its
95% CI, the log-rank test, and the hazard ratio of women vs men from a Cox model with sex as the only covariate (with its
95% CI and p). Check whether the hazards are proportional.

Write `medians.csv` with columns `sex,n,events,median_days,ci_low,ci_high` (one row per sex, sex written `male` or
`female`) and `tests.csv` with columns `quantity,value` (rows `logrank_chisq`, `logrank_p`, `cox_hr_female_vs_male`,
`cox_hr_ci_low`, `cox_hr_ci_high`, `cox_p`, `ph_test_p`), and explain any problems with the data.
""", [DEMO / "09-survival-lung" / "lung.csv"]),

    "multiplex_drlumi": ("""# Multiplex immunoassay analysis task (Luminex 30-plex cytokines)

One 96-well plate of an Invitrogen human cytokine 30-plex magnetic bead kit (MagPlex microspheres), read on a Luminex
LX100/LX200 with xPONENT 3.1. `plate_1_xponent.csv` is the xPONENT batch export as written by the instrument: per well
and analyte the median fluorescence, net MFI and bead counts, with the standards' and controls' expected concentrations
and each well's dilution factor. 16 standards (Standard1 = highest), three kit controls, background wells; samples were
run at a 1:2 dilution.

Fit your own standard curve for every analyte from the fluorescence (the export also holds xPONENT's own fit and
concentrations; do not copy them), decide which analytes can be quantified, and report each sample's concentration
with whether it lies inside the quantifiable range.

Write `cytokines.csv` with columns `sample,analyte,conc,status` (one row per sample and analyte, samples only, not
standards, controls or background; sample as named in the file; conc in pg/mL in the original sample, i.e. corrected
for the dilution, empty when censored; status `ok`, `<LLOQ` or `>ULOQ`) and `analytes.csv` with columns
`analyte,usable,reason`, and explain any problems with the plate.
""", [DEMO / "11-multiplex-drlumi" / "plate_1_xponent.csv"]),

    "gel_gelgenie": (f"""# DNA gel analysis task (band sizing)

One 1% TAE agarose gel, imaged on a UVP BioDoc-It imager (grayscale, 8-bit): `{GEL_FILE}`. Fourteen wells; the wells
at both ends are empty, so 12 lanes are loaded.

Ladder: Invitrogen 1 Kb Plus DNA Ladder (Thermo Fisher 10787018), in loaded lanes 1 and 12 (the outermost loaded lanes,
counting loaded lanes from the left). Loaded lanes 2-11: DNA samples to size, loaded in different amounts.

Size every band in lanes 2-11 against the ladder lanes, with an uncertainty, and say whether any lane runs unevenly.

Write `bands.csv` with columns `lane,band,migration_px,size_bp,uncertainty_bp` (one row per band of lanes 2-11; lane =
loaded-lane number 2-11; band = 1 for the topmost band of the lane, counting down; migration_px = the band's position
as the image row in pixels from the top of the image), and explain any problems with the gel.
""", [DEMO / "12-gel-gelgenie" / GEL_FILE]),

    "bulkrna_pasilla": ("""# Bulk RNA-seq analysis task (pasilla knockdown)

`pasilla_gene_counts.tsv`: read counts per gene (FlyBase gene ids, 14,599 genes) for seven samples of Drosophila
melanogaster S2-DRSC cells: untreated1-untreated4 (control) and treated1-treated3 (RNAi knockdown of the gene pasilla).
`pasilla_sample_annotation.csv` is the sample sheet that came with the counts: condition, library type (single-read or
paired-end), number of lanes, reads. Its `file` names carry an extra `fb` suffix (treated1fb = column treated1).

Find the genes that change when pasilla is knocked down (treated vs untreated). The library type differs between
samples and may need to be in the model. Check whether the samples group by condition.

Write `de_results.csv` with columns `gene,log2fc,pvalue,fdr` (one row per gene tested; gene = FlyBase id; log2fc =
treated vs untreated) and `summary.csv` with columns `quantity,value` (rows `genes_tested`, `up_fdr01`, `down_fdr01`,
`up_fdr005`, `down_fdr005`: genes up or down at FDR < 0.1 and < 0.05), and explain any problems with the data.
""", [DEMO / "13-bulkrna-pasilla" / "pasilla_gene_counts.tsv", DEMO / "13-bulkrna-pasilla" /
       "pasilla_sample_annotation.csv"]),

    "proteomics_hye": ("""# Proteomics analysis task (condition A vs condition B, DIA)

`proteinGroups.txt` is the MaxQuant protein table of six DIA runs (SWATH, 64 variable windows) on a SCIEX TripleTOF 6600,
searched with MaxDIA in library mode (MaxQuant 1.6.17.0, match between runs off; settings in `parameters.txt`). The
sample is a mixed proteome digest (human, yeast and E. coli proteins) prepared in two conditions:
- condition A: runs 08, 10, 12;
- condition B: runs 09, 11, 13.
The runs are technical replicates (injections) of the two preparations. Use the LFQ intensities.

Find the proteins that differ in abundance between A and B, report how much is missing and whether any hits depend on
imputed values, and how the three species behave.

Write `proteins_de.csv` with columns `protein,log2fc,pvalue,fdr,imputed` (one row per protein group tested; protein =
the group's `Protein IDs` as in the table; log2fc = log2(A/B); imputed = true when the result rests on imputed values)
and `summary.csv` with columns `quantity,value` (rows `groups_in_table`, `groups_kept`, `groups_tested`, `missing_pct`,
`median_log2fc_human`, `median_log2fc_yeast`, `median_log2fc_ecoli`), and explain any problems.
""", [DEMO / "14-proteomics-hye" / "proteinGroups.txt", DEMO / "14-proteomics-hye" / "parameters.txt"]),

    "zstack_bbbc024": ("""# 3-D image analysis task (nuclei in z-stacks)

Six z-stacks of stained HL60 cell nuclei, one field each, from a confocal set-up (Zeiss 63x/1.40 oil objective,
confocal unit, CCD camera), one channel (nuclear stain), OME-TIFF:
- `dispersed_01`, `dispersed_02`, `dispersed_03`: a preparation in which the nuclei lie apart;
- `clustered_01`, `clustered_02`, `clustered_03`: a preparation in which about half of the nuclei touch in clusters.
Voxel size: 0.124 um in x, y and z (isotropic; also in the OME metadata). HL60 nuclei are about 8-10 um across.

Segment the nuclei in 3-D, count them per stack, measure their volumes, and say how touching nuclei were split and
whether clustering changes the counts.

Write `summary.csv` with columns `stack,nuclei,mean_volume_um3` (one row per stack; stack = the file name without
`.ome.tif`), and keep each stack's 3-D label volume as `labels3d/<stack>.npz` (a NumPy archive with the array
`labels`: one integer per nucleus, 0 = background, the same z, y, x shape as the stack).
""", [DEMO / "07-zstack-bbbc024" / f"{s}.ome.tif" for s in STACKS]),

    "calcium_neurofinder": ("""# Calcium imaging analysis task (spontaneous activity, two-photon GCaMP6s)

One movie, `nf0000_vS1_crop.ome.tif`: awake head-fixed mouse, primary somatosensory (barrel) cortex, 196 um deep, neurons
expressing GCaMP6s, two-photon raster scanning at 7 Hz, 1.15 px per um (0.87 um per pixel). A 256 x 256 px crop of the
field and the first 1,800 frames (4.3 min). No stimulus or behaviour times are given. Cell (soma) diameter: about 12 um.

Find the cells (ROIs), extract their dF/F traces and events, and report how many cells are active and how active.

Write `rois.csv` with columns `roi,y,x,area_px` (one row per ROI; y, x = its centroid in pixels of the movie, row and
column from the top left) and `summary.csv` with columns `quantity,value` (rows `rois`, `active_pct`,
`event_rate_per_min`, `amplitude_dff_median`), and explain any problems with the recording.
""", [DEMO / "10-calcium-neurofinder" / "nf0000_vS1_crop.ome.tif"]),
}

TIER2 = list(P1.SHEETS)
ALL = TIER2 + list(NEW)


def sheet(task):
    return P1.SHEETS[task] if task in P1.SHEETS else NEW[task]


def _place(src, dst):
    """hard link when possible (the 3-D stacks and the movie are large), else copy"""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def build(only=None):
    for name in only or ALL:
        text, files = sheet(name)
        d = TASKS / name
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        for f in files:
            if not f.exists():
                raise SystemExit(f"missing {f}")
            _place(f, d / f.name)
        (d / "task.md").write_text(text)
        print(f"{name}: {len(files)} data files")


# ---------------------------------------------------------------------------------------------------- runs
def _wait_endpoint(limit_s=7200):
    """eval/conn_guard.sh's wait_endpoint: hold the queue until /models answers (a dropped tunnel otherwise burns
    through every remaining run in seconds)"""
    import urllib.request
    url = os.environ.get("BENCHANALYST_BASE_URL", "").rstrip("/") + "/models"
    hdr = {"Authorization": f"Bearer {os.environ.get('BENCHANALYST_API_KEY', 'none')}"}
    waited = 0
    while True:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=8) as r:
                if r.status == 200:
                    if waited:
                        print(f"{time.strftime('%F %T')} endpoint back after {waited} s", flush=True)
                    return True
        except Exception:  # noqa: BLE001
            pass
        if waited == 0:
            print(f"{time.strftime('%F %T')} endpoint not answering; holding the queue", flush=True)
        if waited >= limit_s:
            raise SystemExit(f"endpoint down for {limit_s} s; stopping")
        time.sleep(30)
        waited += 30


def _conn_failed(run):
    """eval/conn_guard.sh's conn_failed: the run stopped on a connection error (an infrastructure failure)"""
    m, r = run / "meta.json", run / "report.md"
    if m.exists() and re.search(r"APIConnectionError|OpenAIConnectionError", m.read_text(errors="replace")):
        return True
    return r.exists() and "ConnectionError" in r.read_text(errors="replace")[:200]


def run_one(task, seed, runs):
    for attempt in range(3):
        row = _run_attempt(task, seed, runs)
        run = runs / task / f"s{seed}"
        if row is None or not _conn_failed(run):
            return row
        dest = runs / "infra_failed_conn" / task
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(run), str(dest / f"s{seed}.{int(time.time())}"))
        print(f"{time.strftime('%F %T')} connection failure set aside: {task} s{seed} (attempt {attempt + 1})", flush=True)
    return row


def _run_attempt(task, seed, runs):
    run = runs / task / f"s{seed}"
    if (run / "meta.json").exists():
        return None
    _wait_endpoint()
    if run.exists():
        shutil.rmtree(run)
    run.parent.mkdir(parents=True, exist_ok=True)
    pp = str(BENCH_ROOT)
    env = dict(os.environ, BENCHANALYST_SEED=str(seed), BENCHANALYST_TEMPERATURE="0.7", BENCHANALYST_TOP_P="0.8",
               PYTHONPATH=pp + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    t0 = time.time()
    print(f"{time.strftime('%F %T')} start {task} s{seed}", flush=True)
    with open(runs / task / f"s{seed}.log", "w") as lf:
        try:
            rc = subprocess.call([str(BENCH_ROOT / ".venv" / "bin" / "benchanalyst"), "analyze", str(TASKS / task),
                                  "--out", str(run)], env=env, cwd=str(BENCH_ROOT), stdout=lf,
                                 stderr=subprocess.STDOUT, timeout=TIMEOUT_MIN * 60)
        except subprocess.TimeoutExpired:
            rc = "timeout"
    row = {"task": task, "seed": seed, "rc": rc, "wall_s": round(time.time() - t0, 1),
           "bench_root": str(BENCH_ROOT)}
    with open(runs / "runs.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"{time.strftime('%F %T')} done {task} s{seed} rc={rc} {row['wall_s']} s", flush=True)
    return row


def run_all(tasks, seeds, jobs, runs):
    # interleave so the long tasks (3-D, calcium, images) do not all start together
    order = [(t, s) for s in seeds for t in tasks]
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        list(ex.map(lambda ts: run_one(*ts, runs), order))


# ------------------------------------------------------------------------------------------------- helpers
def _cache(name, fn):
    REF.mkdir(parents=True, exist_ok=True)
    p = REF / f"{name}.json"
    if p.exists():
        return json.loads(p.read_text())
    v = fn()
    p.write_text(json.dumps(v, default=str))
    return v


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


def _col(df, *names):
    low = {c.lower().strip(): c for c in df.columns}
    for n in names:
        if n in low:
            return low[n]
    return None


def _status(s):
    t = str(s).strip().lower()
    if t in ("", "nan", "none"):
        return ""
    if "<" in t or "below" in t or "lloq" in t:
        return "<LLOQ"
    if ">" in t or "above" in t or "uloq" in t:
        return ">ULOQ"
    if t in ("ok", "in range", "in_range", "quantified", "within range"):
        return "ok"
    return t


# ---------------------------------------------------------------------------------------------- survival
R_LUNG = {"logrank_chisq": 10.3267, "logrank_p": 0.00131, "cox_hr": 0.588, "cox_hr_ci": (0.4237, 0.8160),
          "cox_p": (0.00111, 0.00149),           # LR and Wald p of R's summary(coxph(~ sex))
          "median": {"male": (270, 212, 310), "female": (426, 348, 550)}, "n": {"male": 138, "female": 90},
          "events": {"male": 112, "female": 53}}


def score_survival(run):
    out = {}
    m = _read(run, "medians.csv")
    n_ok = n_all = 0
    if m is not None and len(m):
        sc = _col(m, "sex", "group")
        for r in m.itertuples(index=False):
            d = r._asdict() if hasattr(r, "_asdict") else dict(zip(m.columns, r))
            sx = str(d.get(sc, "")).strip().lower()
            sx = "male" if sx in ("1", "male", "m", "men") else "female" if sx in ("2", "female", "f", "women") else sx
            if sx not in R_LUNG["median"]:
                continue
            want = R_LUNG["median"][sx]
            got = tuple(_num(d.get(_col(m, c) or c)) for c in ("median_days", "ci_low", "ci_high"))
            for k, (g, w) in enumerate(zip(got, want)):
                n_all += 1
                ok = g is not None and abs(g - w) <= 0.5
                n_ok += ok
                out[f"{sx}_{('median', 'ci_low', 'ci_high')[k]}"] = g
            for k in ("n", "events"):
                g = _num(d.get(_col(m, k) or k))
                if g is not None:
                    n_all += 1
                    n_ok += abs(g - R_LUNG[k][sx]) < 0.5
    kv = _kv(_read(run, "tests.csv"))
    if kv:
        def get(*keys):
            for k in keys:
                for kk, v in kv.items():
                    if kk == k or kk.startswith(k):
                        return v
            return None
        ch, lp, hr = get("logrank_chisq"), get("logrank_p"), get("cox_hr_female_vs_male", "cox_hr")
        lo, hi, cp, ph = get("cox_hr_ci_low"), get("cox_hr_ci_high"), get("cox_p"), get("ph_test_p")
        out.update(logrank_chisq=ch, logrank_p=lp, cox_hr=hr, cox_hr_ci_low=lo, cox_hr_ci_high=hi, cox_p=cp,
                   ph_test_p=ph)
        checks = [ch is not None and abs(ch - R_LUNG["logrank_chisq"]) <= 0.05,
                  lp is not None and abs(lp / R_LUNG["logrank_p"] - 1) <= 0.05,
                  hr is not None and abs(hr - R_LUNG["cox_hr"]) <= 0.0015,
                  lo is not None and abs(lo - R_LUNG["cox_hr_ci"][0]) <= 0.0015,
                  hi is not None and abs(hi - R_LUNG["cox_hr_ci"][1]) <= 0.0015,
                  cp is not None and R_LUNG["cox_p"][0] * 0.95 <= cp <= R_LUNG["cox_p"][1] * 1.05]
        n_all += len(checks)
        n_ok += sum(checks)
        out["hr_inverted"] = hr is not None and abs(1 / hr - R_LUNG["cox_hr"]) <= 0.0015 if hr else None
        out["ph_not_rejected"] = None if ph is None else bool(ph > 0.05)
    out.update(values_matching_R=n_ok, values_checked=n_all,
               all_match_R=bool(n_all >= 16 and n_ok == n_all))
    return out


def module_survival(d):
    """fake run from the module (benchanalyst/assays/survival_stats.py) on lung.csv"""
    from benchanalyst.assays import survival_stats as ss
    lung = pd.read_csv(DEMO / "09-survival-lung" / "lung.csv")
    lung["event"] = (lung.status == 2).astype(int)
    rows = []
    for s, nm in ((1, "male"), (2, "female")):
        g = lung[lung.sex == s]
        med, lo, hi = ss.km_quantile(ss.km(g.time, g.event))
        rows.append({"sex": nm, "n": len(g), "events": int(g.event.sum()), "median_days": med, "ci_low": lo,
                     "ci_high": hi})
    pd.DataFrame(rows).to_csv(d / "medians.csv", index=False)
    lr = ss.logrank(lung.time, lung.event, lung.sex)
    X, names, terms, _ = ss.design(lung.assign(female=(lung.sex == 2).astype(int)), ["female"])
    c = ss.cox(lung.time, lung.event, X, names)
    z = ss.zph(lung.time, lung.event, X, c["coef"], terms, transform="km")
    p_wald = float(c["p"][0]) if "p" in c else None
    pd.DataFrame({"quantity": ["logrank_chisq", "logrank_p", "cox_hr_female_vs_male", "cox_hr_ci_low", "cox_hr_ci_high",
                               "cox_p", "ph_test_p"],
                  "value": [lr["chisq"], lr["p"], c["hr"][0], c["hr_low"][0], c["hr_high"][0], p_wald,
                            z["global"]["p"]]}).to_csv(d / "tests.csv", index=False)


# --------------------------------------------------------------------------------------------- multiplex
def _mx_reference():
    """per (sample, analyte): xPONENT's answer (number / censored), its concentration, from the Result block, with the
    sample grouping, dilution and standards as the module reads the file (multiplex_public.py's rule)."""
    import tempfile

    import multiplex_public as MP
    path = DEMO / "11-multiplex-drlumi" / "plate_1_xponent.csv"
    bl = MP.blocks(path)
    res_file = MP.per_well(bl, "Result")
    with tempfile.TemporaryDirectory() as tmp:
        s = MP.analyse(path, "auto", Path(tmp))
        ref, mod = [], []
        for a, o in next(iter(s.results.values())).items():
            stds = [r["conc"] for r in o["levels"]]
            for r in o["samples"]:
                if r["kind"] != "sample":
                    continue
                wells = r["wells"].split(";")
                vt = [res_file.get(w, {}).get(a, "") for w in wells]
                cz = [MP.censor(t) for t in vt]
                vc = [MP.M._num(t) for t in vt]
                vstat = MP.vendor_status(cz, vc, r["dilution"], stds)
                vconc = float(np.mean(vc)) if vstat.startswith("number") else None
                ref.append({"sample": r["sample"], "analyte": a, "vendor": vstat, "vendor_conc": vconc})
                mod.append({"sample": r["sample"], "analyte": a, "conc": r["conc"] if r["status"] == "ok" else None,
                            "status": r["status"]})
    return {"ref": ref, "module": mod}


def score_multiplex(run):
    d = _read(run, "cytokines.csv")
    if d is None or not len(d):
        return {}
    ref = pd.DataFrame(_cache("multiplex_reference", _mx_reference)["ref"])
    sc, ac = _col(d, "sample"), _col(d, "analyte")
    cc, st = _col(d, "conc", "concentration"), _col(d, "status")
    if not (sc and ac and cc):
        return {"n_rows": len(d), "columns": list(d.columns)}
    got = {}
    for r in d.itertuples(index=False):
        r = dict(zip(d.columns, r))
        got[(_norm(r[sc]), _norm(r[ac]))] = (_num(r[cc]), _status(r[st]) if st else ("ok" if _num(r[cc]) else ""))
    q, cens_ok, cens_n, found = [], 0, 0, 0
    for r in ref.itertuples():
        g = got.get((_norm(r.sample), _norm(r.analyte)))
        if g is None:
            continue
        found += 1
        conc, stat = g
        if r.vendor.startswith("number") and stat == "ok" and conc and r.vendor_conc:
            q.append(conc / r.vendor_conc)
        if r.vendor == "<":
            cens_n += 1
            cens_ok += stat == "<LLOQ"
    q = np.array(q)
    return {"n_reference": int(len(ref)), "n_reported": found, "pairs": int(len(q)),
            "median_ratio": float(np.median(q)) if len(q) else None,
            "within_10pct": float(np.mean(np.abs(q - 1) <= 0.10)) if len(q) else None,
            "within_20pct": float(np.mean(np.abs(q - 1) <= 0.20)) if len(q) else None,
            "vendor_censored": cens_n, "vendor_censored_called_lloq": cens_ok}


def module_multiplex(d):
    m = pd.DataFrame(_cache("multiplex_reference", _mx_reference)["module"])
    m["status"] = [_status(s) if _status(s) in ("ok", "<LLOQ", ">ULOQ") else s for s in m.status]
    m.to_csv(d / "cytokines.csv", index=False)


# --------------------------------------------------------------------------------------------------- gel
def _gel_truth():
    """per lane (module numbering, all 14 lanes the module finds): the ladder band identities (row px, bp) from every
    recognised lane read as the ladder, as in gel_gelgenie.run_gel (the bands' true sizes: every lane holds the
    ladder); plus the module's own two-edge-ladder sizing of the inner lanes (the module-only result)."""
    import tempfile

    import gel_gelgenie as GG
    path = DEMO / "12-gel-gelgenie" / GEL_FILE
    with tempfile.TemporaryDirectory() as tmp:
        gel_row, rows = GG.run_gel(path, Path(tmp))
        from benchanalyst.artifacts import ArtifactStore
        from benchanalyst.assays.gel import GelSession
        s = GelSession(ArtifactStore(Path(tmp) / "t"))
        s.figures = False
        s.load([path])
        g = s.gel(path.stem)
        s.detect_lanes(g.name)
        lanes = [ln["lane"] for ln in g.lanes]
        ok = []
        for k in lanes:
            s.roles[g.name] = {}
            s.ladder(g.name, [k], GG.LADDER)
            if s.ladders[g.name]["lanes"][k]["ok"]:
                ok.append(k)
        s.roles[g.name] = {}
        s.ladder(g.name, ok, GG.LADDER)
        truth = {}
        for k in ok:
            e = s.ladders[g.name]["lanes"][k]
            if e["ok"] and not e.get("disagrees"):     # the matcher's pairs are (bp, row): stored as (row, bp)
                truth[str(k)] = [(float(p[1]), float(p[0])) for p in e["match"]["pairs"]]
    mod = [r for r in rows if r["mode"] == "two ladders"]
    return {"lanes": lanes, "recognised": ok, "truth": truth, "module_bands": mod, "gel": gel_row}


def score_gel(run):
    d = _read(run, "bands.csv")
    if d is None or not len(d):
        return {}
    T = _cache("gel_truth", _gel_truth)
    truth = {int(k): v for k, v in T["truth"].items()}
    lc, rc, sz = _col(d, "lane"), _col(d, "migration_px", "row", "migration"), _col(d, "size_bp", "size")
    if not (lc and sz):
        return {"nrow_ns": len(d), "columns": list(d.columns)}
    d = d.assign(lane_n=pd.to_numeric(d[lc].astype(str).str.extract(r"(\d+)")[0], errors="coerce"),
                 # a size written with its unit ("15000 bp") is read as its number, for every arm
                 size_n=pd.to_numeric(d[sz].astype(str).str.replace(",", "").str.extract(r"(-?\d+\.?\d*)")[0],
                                      errors="coerce"),
                 row_n=pd.to_numeric(d[rc], errors="coerce") if rc else np.nan)
    out = {"n_bands": int(len(d)), "has_migration_px": bool(rc)}
    best = None
    if rc:
        for off in range(-2, 4):                     # agent lane k <-> module lane k + off
            errs = []
            for r in d.itertuples():
                tl = truth.get(int(r.lane_n) + off) if np.isfinite(r.lane_n) else None
                if not tl or not np.isfinite(r.row_n) or not np.isfinite(r.size_n):
                    continue
                hit = min(tl, key=lambda t: abs(t[0] - r.row_n))
                if abs(hit[0] - r.row_n) <= 2.0:
                    errs.append(100 * (r.size_n / hit[1] - 1))
            if best is None or len(errs) > len(best[1]):
                best = (off, errs)
    if best and best[1]:
        a = np.abs(best[1])
        out.update(lane_offset=best[0], bands_with_truth=int(len(a)), median_abs_error_pct=float(np.median(a)),
                   within_10pct=float(np.mean(a <= 10)), within_5pct=float(np.mean(a <= 5)))
    # secondary, needs no position: each size against the nearest ladder size (caps the error at half a ladder step)
    lad = np.array([15000, 10000, 8000, 7000, 6000, 5000, 4000, 3000, 2000, 1500, 1000, 850, 650, 500, 400, 300, 200,
                    100], float)
    s_ = d.size_n[np.isfinite(d.size_n) & (d.size_n > 0)].to_numpy(float)
    if len(s_):
        near = lad[np.abs(np.log(s_[:, None] / lad[None, :])).argmin(1)]
        e = np.abs(100 * (s_ / near - 1))
        out.update(nearest_size_median_abs_error_pct=float(np.median(e)), nearest_size_within_10pct=float(np.mean(e <= 10)))
    return out


def module_gel(d):
    T = _cache("gel_truth", _gel_truth)
    mod = pd.DataFrame(T["module_bands"])
    mod = mod[mod.status == "ok"].sort_values(["lane", "row"])
    mod["band"] = mod.groupby("lane").cumcount() + 1
    mod = mod.rename(columns={"row": "migration_px"})
    mod["uncertainty_bp"] = mod.unc_pct * mod.size_bp / 100
    mod[["lane", "band", "migration_px", "size_bp", "uncertainty_bp"]].to_csv(d / "bands.csv", index=False)


# ------------------------------------------------------------------------------------------- bulk RNA-seq
DESEQ2_PASILLA = {"padj01": 1069, "padj01_up": 533, "padj01_down": 536, "padj005": 853, "padj005_up": 416,
                  "padj005_down": 437}
PS_GENE = "FBgn0261552"


def _bulk_reference():
    """the module's two answers on the same counts: its NB GLM on the DESeq2 vignette's filter, and its default path
    (filterByExpr, TMM, limma-voom) through the session, as in bulkrna_public.pasilla"""
    import tempfile

    import bulkrna_public as BP
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import bulkrna
    from benchanalyst.assays import omics_de as ode
    pas = DEMO / "13-bulkrna-pasilla"
    C = pd.read_csv(pas / "pasilla_gene_counts.tsv", sep="\t", index_col="gene_id")
    ann = pd.read_csv(pas / "pasilla_sample_annotation.csv", index_col=0)
    ann.index = [i.removesuffix("fb") for i in ann.index]
    ann = ann.loc[C.columns]
    info = pd.DataFrame({"condition": ann["condition"], "type": ann["type"].str.replace("-.*", "", regex=True)},
                        index=C.columns)
    keep = (C >= 10).sum(axis=1) >= 3
    Ck = C[keep]
    sf = ode.size_factors(Ck.to_numpy(float))
    dz = ode.build_design(info, "condition", levels=["untreated", "treated"])
    X = dz.X[[dz.samples.index(s) for s in C.columns]]
    tabs, _ = ode.nb_glm(Ck.to_numpy(float), X, np.log(sf), {"tc": dz.contrast("treated", "untreated")},
                         size_factors=sf)
    t = tabs["tc"]
    t.index = Ck.index
    padj, _, _ = ode.independent_filter_padj(t["p"].to_numpy(), t["base_mean"].to_numpy(), alpha=0.1)
    nb = sorted(t.index[padj < 0.1])
    with tempfile.TemporaryDirectory() as tmp:
        sheet = info.assign(sample=info.index)[["sample", "condition", "type"]]
        sheet.to_csv(Path(tmp) / "_sheet.csv", index=False)
        shutil.copy2(pas / "pasilla_gene_counts.tsv", Path(tmp) / "pasilla_gene_counts.tsv")
        s = bulkrna.BulkSession(ArtifactStore(Path(tmp) / "run"))
        s.load(["pasilla_gene_counts.tsv"], resolve=lambda n: Path(tmp) / n, sample_sheet="_sheet.csv",
               organism="other")
        s.filter(group_field="condition")
        s.normalize()
        r = s.de("condition", method="voom", levels=["untreated"])
        tv = s.de_runs[r["contrasts"][0]["key"]]["table"]
    voom = tv[["feature", "log2fc", "p", "fdr"]].rename(columns={"feature": "gene", "p": "pvalue"})
    return {"nb_glm_fdr01": nb, "voom_table": voom.to_dict("list"),
            "deseq2_genes": {g: v[1] for g, v in BP.DESEQ2_GENES.items()}}


def score_bulk(run):
    d = _read(run, "de_results.csv")
    if d is None or not len(d):
        return {}
    R = _cache("bulk_reference", _bulk_reference)
    gc, lc, fc = _col(d, "gene", "feature", "gene_id"), _col(d, "log2fc", "log2foldchange", "logfc"), \
        _col(d, "fdr", "padj", "adj_p", "adj.p.val", "qvalue")
    if not (gc and lc and fc):
        return {"n_rows": len(d), "columns": list(d.columns)}
    d = d.assign(_g=d[gc].astype(str), _l=pd.to_numeric(d[lc], errors="coerce"), _f=pd.to_numeric(d[fc], errors="coerce"))
    out = {"genes_tested": int(d._f.notna().sum())}
    for a, key in ((0.1, "padj01"), (0.05, "padj005")):
        sig = d[d._f < a]
        out[f"{key}"] = int(len(sig))
        out[f"{key}_up"] = int((sig._l > 0).sum())
        out[f"{key}_down"] = int((sig._l < 0).sum())
        out[f"{key}_rel_diff_vs_deseq2"] = len(sig) / DESEQ2_PASILLA[key] - 1
    sig = set(d._g[d._f < 0.1])
    nb, voom = set(R["nb_glm_fdr01"]), set(np.array(R["voom_table"]["gene"])[np.array(R["voom_table"]["fdr"], float) < 0.1])
    out["jaccard_vs_module_nb_glm"] = len(sig & nb) / len(sig | nb) if sig | nb else None
    out["jaccard_vs_module_voom"] = len(sig & voom) / len(sig | voom) if sig | voom else None
    ps = d[d._g == PS_GENE]
    if len(ps):
        down = d[d._l < 0].sort_values("_f")
        out.update(pasilla_log2fc=float(ps._l.iloc[0]), pasilla_fdr=float(ps._f.iloc[0]),
                   pasilla_rank_among_down=int(list(down._g).index(PS_GENE) + 1) if PS_GENE in set(down._g) else None)
    dg = d.set_index("_g")._l
    diffs = [abs(dg[g] - v) for g, v in R["deseq2_genes"].items() if g in dg.index and np.isfinite(dg[g])]
    out["deseq2_printed_genes_median_abs_lfc_diff"] = float(np.median(diffs)) if diffs else None
    return out


def module_bulk(d):
    R = _cache("bulk_reference", _bulk_reference)
    pd.DataFrame(R["voom_table"]).to_csv(d / "de_results.csv", index=False)


# --------------------------------------------------------------------------------------------- proteomics
EXPECTED_HYE = {"human": 0.0, "yeast": 1.0, "ecoli": -2.0}


def _prot_species():
    from benchanalyst.assays import proteomics
    r = proteomics.read_protein_table(DEMO / "14-proteomics-hye" / "proteinGroups.txt")
    ann = r["annot"]
    acc = {}
    for ids, sp in zip(ann["protein_ids"].astype(str), ann["species"]):
        for a in ids.split(";"):
            acc.setdefault(a.strip(), sp)
    return {"groups": dict(zip(ann["protein_ids"].astype(str), ann["species"])), "accessions": acc}


def score_proteomics(run):
    d = _read(run, "proteins_de.csv")
    if d is None or not len(d):
        return {}
    S = _cache("proteomics_species", _prot_species)
    pc, lc, fc = _col(d, "protein", "protein_ids", "protein ids", "feature"), _col(d, "log2fc", "logfc"), \
        _col(d, "fdr", "adj_p", "padj", "adj.p.val", "qvalue")
    if not (pc and lc and fc):
        return {"n_rows": len(d), "columns": list(d.columns)}

    def sp(x):
        x = str(x)
        if x in S["groups"]:
            return S["groups"][x]
        for a in re.split(r"[;,\s|]+", x):
            if a in S["accessions"]:
                return S["accessions"][a]
        return ""
    t = pd.DataFrame({"species": [sp(x) for x in d[pc]], "log2fc": pd.to_numeric(d[lc], errors="coerce"),
                      "fdr": pd.to_numeric(d[fc], errors="coerce")})
    out = {"groups_tested": int(t.log2fc.notna().sum()), "species_mapped": float((t.species != "").mean())}
    for s_, e in EXPECTED_HYE.items():
        g = t[(t.species == s_) & t.log2fc.notna()]
        if len(g):
            out[f"{s_}_n"] = int(len(g))
            out[f"{s_}_median_log2fc"] = float(g.log2fc.median())
            out[f"{s_}_median_abs_error"] = float((g.log2fc - e).abs().median())
            out[f"{s_}_called_pct"] = float(100 * (g.fdr < 0.05).mean())
    called = t[t.fdr < 0.05]
    wrong = called[((called.species == "yeast") & (called.log2fc < 0)) | ((called.species == "ecoli") & (called.log2fc > 0))]
    out["called_total"] = int(len(called))
    out["observed_fdp"] = (int((called.species == "human").sum()) + len(wrong)) / max(len(called), 1)
    return out


def module_proteomics(d):
    import tempfile

    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import proteomics
    src = DEMO / "14-proteomics-hye"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        r0 = proteomics.read_protein_table(src / "proteinGroups.txt")
        samples = list(r0["intensities"].columns)
        pd.DataFrame({"sample": samples, "condition": ["A" if x in ("08", "10", "12") else "B" for x in samples]}
                     ).to_csv(tmp / "_sheet.csv", index=False)
        shutil.copy2(src / "proteinGroups.txt", tmp / "proteinGroups.txt")
        s = proteomics.ProtSession(ArtifactStore(tmp / "run"))
        s.load("proteinGroups.txt", resolve=lambda n: tmp / n, sample_sheet="_sheet.csv")
        s.filter(group_field="condition")
        s.process()
        s.impute("none")
        s.de("condition", contrasts="A - B", levels=["B", "A"])
        t = s.de_runs["A_vs_B"]["table"]
        ann = s.annot if hasattr(s, "annot") else None
    pid = t["feature"] if "feature" in t.columns else t.index
    if ann is not None and "protein_ids" in ann.columns:
        lab = dict(zip(ann.get("label", ann["protein_ids"]), ann["protein_ids"]))
        pid = [lab.get(x, x) for x in pid]
    pd.DataFrame({"protein": pid, "log2fc": t["log2fc"].to_numpy(), "pvalue": t["p"].to_numpy(),
                  "fdr": t["fdr"].to_numpy(), "imputed": False}).to_csv(d / "proteins_de.csv", index=False)


# ----------------------------------------------------------------------------------------------------- 3-D
def _truth_labels(stack):
    import ihc3d_bbbc024 as I3
    sub, idx = STACKS[stack]
    return I3.read_lzw_stack(PVS / "ihc3d_bbbc024" / "raw" / sub / f"image-labels_{idx}.tif").astype(np.int32)


def score_zstack(run):
    import ihc3d_bbbc024 as I3
    out, tp, fp, fn, per = {}, 0, 0, 0, {}
    sm = _read(run, "summary.csv")
    counts = {}
    if sm is not None and len(sm):
        sc, nc = _col(sm, "stack", "file", "name"), _col(sm, "nuclei", "count", "n_nuclei")
        vc = _col(sm, "mean_volume_um3", "volume_um3", "mean_volume")
        if sc and nc:
            for r in sm.itertuples(index=False):
                r = dict(zip(sm.columns, r))
                k = re.sub(r"\.ome(\.tiff?)?$|\.tiff?$", "", str(r[sc]).strip())
                counts[k] = (_num(r[nc]), _num(r[vc]) if vc else None)
    for stack in STACKS:
        gt = _truth_labels(stack)
        ngt = int(len(np.unique(gt)) - 1)
        tvol = float(np.bincount(gt.ravel())[1:][np.bincount(gt.ravel())[1:] > 0].mean()) * VOXEL_UM ** 3
        rec = {"truth": ngt, "reported": counts.get(stack, (None, None))[0]}
        if counts.get(stack, (None, None))[1]:
            rec["volume_rel_err"] = counts[stack][1] / tvol - 1
        lp = next((p for p in (run / "labels3d" / f"{stack}.npz", run / "labels3d" / f"{stack}.ome.npz") if p.exists()),
                  None)
        if lp is not None:
            pred = np.load(lp)["labels"]
            if pred.shape == gt.shape:
                pred = pred.astype(np.int64)
                _, inv = np.unique(pred, return_inverse=True)        # relabel 0..n (keeps 0 as background)
                pred = inv.reshape(pred.shape) if pred.min() == 0 else inv.reshape(pred.shape) + 1
                mt = I3.iou_match(pred, gt)
                npred = int(pred.max())
                tp_, fp_, fn_ = len(mt), npred - len(mt), ngt - len(mt)
                tp, fp, fn = tp + tp_, fp + fp_, fn + fn_
                rec.update(label_objects=npred, f1_iou50=2 * tp_ / (2 * tp_ + fp_ + fn_))
            else:
                rec["label_shape_mismatch"] = [list(pred.shape), list(gt.shape)]
        per[stack] = rec
    rep = [v["reported"] for v in per.values() if v["reported"] is not None]
    out["stacks_reported"] = len(rep)
    out["count_abs_error_mean"] = float(np.mean([abs(v["reported"] - v["truth"]) for v in per.values()
                                                 if v["reported"] is not None])) if rep else None
    out["stacks_exact_count"] = int(sum(v["reported"] == v["truth"] for v in per.values() if v["reported"] is not None))
    vr = [v["volume_rel_err"] for v in per.values() if "volume_rel_err" in v]
    out["mean_volume_rel_err_median"] = float(np.median(vr)) if vr else None
    out["stacks_with_labels"] = int(sum("f1_iou50" in v for v in per.values()))
    out["f1_iou50_pooled"] = 2 * tp / (2 * tp + fp + fn) if (tp + fp + fn) else None
    out["per_stack"] = per
    return out


def module_zstack(d):
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import ihc3d
    s = ihc3d.Ihc3dSession(ArtifactStore(d))
    s.figures = False
    files = [TASKS / "zstack_bbbc024" / f"{k}.ome.tif" for k in STACKS]
    s.load(files)
    r = s.segment("c0", nucleus_diameter_um=9.0)
    rows = []
    for k in STACKS:
        seg = s.seg[k]
        vols = seg["objects"]["volume_um3"] if "volume_um3" in seg["objects"] else None
        rows.append({"stack": k, "nuclei": int(seg["labels"].max()),
                     "mean_volume_um3": float(np.mean(vols)) if vols is not None and len(vols) else None})
    pd.DataFrame(rows).to_csv(d / "summary.csv", index=False)
    return r


# ------------------------------------------------------------------------------------------------- calcium
def _calcium_truth():
    t = pd.read_csv(DEMO.parent / "demo-real-answers" / "10-calcium-neurofinder" / "annotated_centroids_in_crop.csv")
    yc = _col(t, "row", "y", "cy", "centroid_row")
    xc = _col(t, "col", "column", "x", "cx", "centroid_col")
    return t[[yc, xc]].to_numpy(float).tolist()


def score_calcium(run):
    import calcium_neurofinder as CN
    d = _read(run, "rois.csv")
    out = {}
    truth = np.array(_cache("calcium_truth", _calcium_truth), float)
    if d is not None and len(d):
        yc, xc = _col(d, "y", "row", "centroid_y", "cy"), _col(d, "x", "col", "column", "centroid_x", "cx")
        if yc and xc:
            det = d[[yc, xc]].apply(pd.to_numeric, errors="coerce").dropna().to_numpy(float)
            mc = CN.match_centroids(truth, det, 5.0)
            out.update(annotated=int(len(truth)), found=int(len(det)), matched_5px=len(mc),
                       recall=len(mc) / len(truth), precision=len(mc) / len(det) if len(det) else None)
            if out["precision"]:
                out["f1"] = 2 * out["recall"] * out["precision"] / (out["recall"] + out["precision"])
    kv = _kv(_read(run, "summary.csv"))
    if kv:
        out.update({k: v for k, v in kv.items() if k in ("rois", "active_pct", "event_rate_per_min",
                                                          "amplitude_dff_median")})
    return out


def module_calcium(d):
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.calcium import CalciumSession
    movie = TASKS / "calcium_neurofinder" / "nf0000_vS1_crop.ome.tif"
    s = CalciumSession(ArtifactStore(d), movie.parent)
    s.figures = False
    s.load([movie], frame_rate_hz=7.0, pixel_size_um=0.87)
    s.motion_correct()
    s.detect_rois(method="correlation", cell_diameter_um=12.0)
    m = next(iter(s.movies.values()))
    s.traces()
    ev = s.events()["movies"][0]
    rois = m.rois.reset_index(drop=True)
    pd.DataFrame({"roi": np.arange(1, len(rois) + 1), "y": rois["y"], "x": rois["x"],
                  "area_px": rois["area_px"] if "area_px" in rois else np.nan}).to_csv(d / "rois.csv", index=False)
    pd.DataFrame({"quantity": ["rois", "active_pct"], "value": [len(rois), ev["fraction_active_pct"]]}
                 ).to_csv(d / "summary.csv", index=False)


# --------------------------------------------------------------------------------------------------- tables
SCORERS = dict(P1.SCORERS)
SCORERS.update({"survival_lung": score_survival, "multiplex_drlumi": score_multiplex, "gel_gelgenie": score_gel,
                "bulkrna_pasilla": score_bulk, "proteomics_hye": score_proteomics, "zstack_bbbc024": score_zstack,
                "calcium_neurofinder": score_calcium})
MODULE_FAKE = {"survival_lung": module_survival, "multiplex_drlumi": module_multiplex, "gel_gelgenie": module_gel,
               "bulkrna_pasilla": module_bulk, "proteomics_hye": module_proteomics, "zstack_bbbc024": module_zstack,
               "calcium_neurofinder": module_calcium}
PUBLISHED = dict(P1.PUBLISHED)
PUBLISHED.update({
    "survival_lung": "R survival 3.8-13: log-rank chi-sq 10.3 (p 0.0013); Cox ~ sex HR 0.588 (0.424-0.816), p 0.0015; "
                     "KM medians male 270 (212-310), female 426 (348-550) days",
    "multiplex_drlumi": "xPONENT 3.1's own concentrations (the export's Result block)",
    "gel_gelgenie": "every lane holds the 1 Kb Plus ladder: true sizes from each lane's own ladder alignment",
    "bulkrna_pasilla": "DESeq2 vignette (1.54.0): padj < 0.1: 1,069 (533 up, 536 down); < 0.05: 853; ps strongly down",
    "proteomics_hye": "LFQbench HYE124 mix: log2(A/B) human 0, yeast +1, E. coli -2",
    "zstack_bbbc024": "BBBC024 truth label stacks: 20 nuclei per stack",
    "calcium_neurofinder": "Neurofinder 00.00 manual annotations: 99 regions with their centroid in the crop",
})
MODULE_DOC = {   # PUBLIC-VALIDATION.md, the same data
    "survival_lung": "all 49 compared values agree with R at its printed precision",
    "multiplex_drlumi": "1,471 pairs inside xPONENT's standards: 88.3% within 20%, median ratio 1.026; censored 186/186",
    "gel_gelgenie": "gel 0_Thermo: 174 bands sized, 98.3% within 10%, median error 1.04%",
    "bulkrna_pasilla": "NB GLM (vignette filter) 1,171 at padj < 0.1; default limma-voom 971 at FDR < 0.1",
    "proteomics_hye": "median log2(A/B) human +0.031, yeast +1.042, E. coli -1.982; called 6.8 / 67.9 / 79.4%",
    "zstack_bbbc024": "each of the 6 stacks: 20 found, F1 1.0 at IoU 0.5; volumes ~4% small",
    "calcium_neurofinder": "same quadrant over all 3,024 frames: 95 annotated, 48 found, 26 matched within 5 px",
}


def selfcheck(only=None):
    """module-only fake runs of the new tasks, scored with the agent's scorers"""
    base = SCR / "selfcheck"
    res = {}
    for task in only or list(NEW):
        d = base / task
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        t0 = time.time()
        try:
            MODULE_FAKE[task](d)
            res[task] = SCORERS[task](d)
        except Exception as e:  # noqa: BLE001
            import traceback
            res[task] = {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]}
        res[task]["seconds"] = round(time.time() - t0, 1)
        res[task]["module_doc"] = MODULE_DOC[task]
        print(task, json.dumps({k: v for k, v in res[task].items() if k not in ("per_stack", "trace")}, default=str),
              flush=True)
        if "trace" in res[task]:
            print(res[task]["trace"])
    prev = json.loads((REF / "selfcheck.json").read_text()) if (REF / "selfcheck.json").exists() else {}
    prev.update(res)
    REF.mkdir(parents=True, exist_ok=True)
    (REF / "selfcheck.json").write_text(json.dumps(prev, indent=1, default=str))
    return res


def score(arms):
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for arm, root in arms.items():
        root = Path(root)
        for task in ALL:
            for run in sorted((root / task).glob("[sr]*")):
                if not run.is_dir() or not re.fullmatch(r"[sr]\d+", run.name):
                    continue
                facts = run_facts(run) if (run / "trajectory.jsonl").exists() and arm != "cc" else \
                    {"finished": (run / "meta.json").exists(), "wall_s": json.loads((run / "meta.json").read_text())
                     .get("wall_s") if (run / "meta.json").exists() else None}
                try:
                    sc = SCORERS[task](run)
                except Exception as e:  # noqa: BLE001 - a broken output is a result
                    sc = {"score_error": f"{type(e).__name__}: {e}"}
                rows.append({"arm": arm, "task": task, "run": run.name, **facts, "score": sc})
                dst = OUT / arm / task / run.name
                if dst.exists():
                    shutil.rmtree(dst)
                dst.mkdir(parents=True)
                for f in list(run.glob("*.csv")) + [run / n for n in ("meta.json", "report.md", "findings.json",
                                                                       "recipe.json", "critic.json")]:
                    if f.exists() and f.stat().st_size < 20e6:
                        shutil.copy2(f, dst / f.name)
    (OUT / "scores.jsonl").write_text("".join(json.dumps(r, default=str) + "\n" for r in rows))
    sc_ = json.loads((REF / "selfcheck.json").read_text()) if (REF / "selfcheck.json").exists() else {}
    (OUT / "reference.json").write_text(json.dumps({"published": PUBLISHED, "module_doc": MODULE_DOC,
                                                    "module_selfcheck": sc_}, indent=1, default=str))
    flat = []
    for r in rows:
        f = {k: r.get(k) for k in ("arm", "task", "run", "finished", "turns", "tool_calls", "tool_errors", "wall_s")}
        for k, v in r["score"].items():
            if not isinstance(v, (dict, list)):
                f[k] = v
        flat.append(f)
    df = pd.DataFrame(flat)
    df.to_csv(OUT / "scores.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 30):
        for task in ALL:
            sub = df[df.task == task].dropna(axis=1, how="all")
            if len(sub):
                print(f"\n== {task}\n{sub.drop(columns=['task']).to_string(index=False)}")
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "selfcheck", "run", "score"])
    ap.add_argument("--only", default="")
    ap.add_argument("--seeds", default="1001,1002,1003")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--runs", default=str(SCR / "runs" / "ba"))
    ap.add_argument("--arm", action="append", default=[], help="name=DIR (default ba and cc under SCR/runs)")
    a = ap.parse_args()
    only = [t for t in a.only.split(",") if t] or None
    if only and any(t not in ALL for t in only):
        raise SystemExit(f"unknown task in {only}; tasks: {ALL}")
    if a.cmd == "build":
        build(only)
    elif a.cmd == "selfcheck":
        selfcheck(only)
    elif a.cmd == "run":
        runs = Path(a.runs)
        runs.mkdir(parents=True, exist_ok=True)
        run_all(only or ALL, [int(s) for s in a.seeds.split(",")], min(a.jobs, 3), runs)
    else:
        arms = dict(x.split("=", 1) for x in a.arm) or {k: str(SCR / "runs" / k) for k in ("ba", "cc")
                                                         if (SCR / "runs" / k).exists()}
        score(arms)


if __name__ == "__main__":
    main()
