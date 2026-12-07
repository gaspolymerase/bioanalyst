"""The Qwen4 matrix (eval/QWEN4-MATRIX.md; exploratory): every analysis type, BenchAnalyst's final version against the
same local model in plain Python and Biomni A1, all three on Qwen4, with Claude Code's existing runs beside them.

    source deploy/cluster_env.sh
    .venv/bin/python eval/qwen4_matrix.py run          # the queue (priority order, 5 slots, at most 4 CPU-heavy)
    .venv/bin/python eval/qwen4_matrix.py collect      # long.csv (every attempted run, CC's reused runs included)
    .venv/bin/python eval/qwen4_matrix.py status

Arms (seeds 1001-1003, temperature 0.7, top_p 0.8 where the runner takes them; all three on the same Qwen4 server):
  BA  `benchanalyst analyze` from the frozen eval-v2.0 checkout (BA_ROOT), batch mode, its own 45-minute limit
  SB  baselines/ada_agent.py from the frozen eval-v1.1 checkout (SB_ROOT), as in rounds 1-2 and round S
  BI  Biomni A1 0.0.8 (baselines/run_biomni.py of eval-v1.1, ~/Code/cs2680-scratch/venv-biomni-full)
  CC  Claude Code's runs on the same task folders, reused (no new runs)
Task sets, in queue order (fixed before any run; one task set per analysis type that has Claude Code runs):
  a. public: the 14 tasks of eval/public_agent_suite2.py (outer limit 100 min, as that suite)
  b. scrna: round 3's 10 CELLxGENE sets
  c. flow: the eval-v1.1 HSCT task; elisa: the 5 eval-v1.1 ELISA plates
  d. seaad: the first 6 of round 2's donors (NeuN)
No run starts after 2026-12-06 22:00 (CUTOFF). A run that dies on the connection to the model is an infrastructure
failure: set aside under runs/infra_failed_conn/ and re-run (up to 3 attempts).

Scoring: one accuracy per run on a 0-1 scale (1 = matches the reference; ACC below), intention to treat: a run without
the scored output gets 0. long.csv holds every attempted run with its status (ok / failed / timeout / infra).
"""

import argparse
import ast
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "eval"), str(ROOT)]
HOME = Path.home()
D = HOME / "Code/cs2680-scratch/benchanalyst-data"
SCR = Path(os.environ.get("MATRIX_SCRATCH", HOME / "Code/cs2680-scratch/qwen4-matrix"))
RUNS = SCR / "runs"
OUT = ROOT / "eval/results/2026-12-06-qwen4-matrix"
BA_ROOT = Path(os.environ.get("BA_ROOT", HOME / "Code/cs2680-eval-v2.0/project"))
SB_ROOT = Path(os.environ.get("SB_ROOT", HOME / "Code/cs2680-eval/project"))
BV = Path(os.environ.get("BIOMNI_VENV", HOME / "Code/cs2680-scratch/venv-biomni-full"))
PA2 = HOME / "Code/cs2680-scratch/public-agent-v18"
BA_TAG = os.environ.get("BA_TAG", "eval-v2.0")
CUTOFF = datetime.datetime.fromisoformat(os.environ.get("MATRIX_CUTOFF", "2026-12-06T22:00"))
SLOTS, HEAVY_SLOTS = int(os.environ.get("MATRIX_SLOTS", 5)), int(os.environ.get("MATRIX_HEAVY", 4))
# a second driver alongside the running one (2026-12-06 14:40, the user asked for a shorter running time): it takes only
# the CPU-heavy runs (scRNA, SEA-AD) the first one has not started, reads its own cap file, skips any run in flight, and
# starts nothing while MATRIX_TOTAL runs are in flight across both drivers (runs.log is the shared record)
HEAVY_ONLY = os.environ.get("MATRIX_HEAVY_ONLY") == "1"
TOTAL = int(os.environ.get("MATRIX_TOTAL", 0))
HEAVY_FILE = os.environ.get("MATRIX_HEAVY_FILE", "heavy_slots")
REPS = (1, 2, 3)
ARMS = ("ba", "sb", "bi")
SYS = {"ba": "BA", "sb": "SB", "bi": "BI", "cc": "CC"}
MODEL = {"ba": "Qwen4-35B-A3B NVFP4 (local)", "sb": "Qwen4-35B-A3B NVFP4 (local)", "bi": "Qwen4-35B-A3B NVFP4 (local)",
         "cc": "Claude Code (the user's subscription)"}

PUBLIC = ["qpcr_yuan2006", "qpcr_livak2001", "plate_gdsc2_del", "plate_bca", "plate_dualluc", "wb_licor_cparp_lot2",
          "if_bbbc013_wortmannin", "survival_lung", "multiplex_drlumi", "gel_gelgenie", "bulkrna_pasilla",
          "proteomics_hye", "zstack_bbbc024", "calcium_neurofinder"]
SCRNA = ["r3_lung_tip_organoid", "r3_small_intestine_fetal", "r3_skin_psoriasis", "r3_liver_immune", "r3_tonsil",
         "r3_kidney_cortex", "r3_prostate", "r3_ovary", "r3_breast_immune", "r3_ofc_nuclei"]
DONORS = ["H19.33.004", "H20.33.016", "H20.33.026", "H21.33.036", "H20.33.004", "H20.33.024"]
ELISA = [f"plate_0{i}" for i in range(5)]
HEAVY_PUBLIC = {"zstack_bbbc024", "calcium_neurofinder"}

# analysis type and family of each task (the figure's rows)
TYPE = {"qpcr_yuan2006": ("qPCR, ddCt (Yuan 2006)", "Molecular biology"),
        "qpcr_livak2001": ("qPCR, fold change (Livak 2001)", "Molecular biology"),
        "plate_gdsc2_del": ("Dose-response IC50 (GDSC2)", "Plate assays"),
        "plate_bca": ("BCA protein assay", "Plate assays"),
        "plate_dualluc": ("Dual luciferase", "Plate assays"),
        "wb_licor_cparp_lot2": ("Western blot (LI-COR)", "Molecular biology"),
        "if_bbbc013_wortmannin": ("IF translocation (BBBC013)", "Imaging & in vivo"),
        "survival_lung": ("Survival analysis", "Imaging & in vivo"),
        "multiplex_drlumi": ("Multiplex immunoassay", "Plate assays"),
        "gel_gelgenie": ("DNA gel sizing", "Molecular biology"),
        "bulkrna_pasilla": ("Bulk RNA-seq (DE genes)", "Cytometry & omics"),
        "proteomics_hye": ("Proteomics (HYE mix)", "Cytometry & omics"),
        "zstack_bbbc024": ("3-D nuclei (BBBC024)", "Imaging & in vivo"),
        "calcium_neurofinder": ("Calcium imaging (Neurofinder)", "Imaging & in vivo"),
        "scrna": ("scRNA-seq cell types (10 sets)", "Cytometry & omics"),
        "seaad": ("Brightfield IHC, NeuN (6 donors)", "Imaging & in vivo"),
        "flow": ("Flow cytometry, HSCT gating", "Cytometry & omics"),
        "elisa": ("ELISA (5 plates)", "Plate assays")}


def clip01(v):
    return None if v is None else float(min(1.0, max(0.0, v)))


def _f(r, k):
    v = r.get(k)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def _species_err(r):
    v = [_f(r, "human_median_log2fc"), _f(r, "yeast_median_log2fc"), _f(r, "ecoli_median_log2fc")]
    if any(x is None for x in v):
        return None
    return max(abs(v[0] - 0), abs(v[1] - 1), abs(v[2] + 2))


def _dualluc(r):
    n, mx = _f(r, "n_compared"), _f(r, "max_rel_diff")
    return None if n is None else (n if (mx if mx is not None else 1) < 0.01 else 0.0)


def _sub(a, b):
    return None if a is None else a - b


# task -> (metric shown, raw value from the scorer's record, accuracy from the raw value, reference)
# accuracy on 0-1 (1 = matches the reference): ARI, F1, r, recall as is; fractional errors 1 - e; counts / items;
# values to match 1 - |value - reference| / |reference|; log2 errors 1 - (2^e - 1); clipped to [0, 1].
ACC = {
    "qpcr_yuan2006": ("ddCt (log2)", lambda r: _f(r, "ddct"), lambda v: 1 - (2 ** abs(v + 0.6848) - 1), "-0.6848 (Yuan 2006)"),
    "qpcr_livak2001": ("fold change", lambda r: _f(r, "fold_change"), lambda v: 1 - abs(v - 5.6) / 5.6, "5.6 (Livak 2001)"),
    "plate_gdsc2_del": ("Pearson r with published log IC50", lambda r: _f(r, "pearson_r_log10_ic50"), lambda v: v, "1"),
    "plate_bca": ("max relative error vs author", lambda r: _f(r, "max_rel_diff"), lambda v: 1 - v, "0"),
    "plate_dualluc": ("constructs within 1% (of 51)", _dualluc, lambda v: v / 51, "51"),
    "wb_licor_cparp_lot2": ("median relative error vs Image Studio", lambda r: _f(r, "normalized_median_rel"),
                            lambda v: 1 - v, "0"),
    "if_bbbc013_wortmannin": ("Z'", lambda r: _f(r, "zprime_reported"), lambda v: 1 - abs(v - 0.94) / 0.94,
                              "0.94 (published)"),
    "survival_lung": ("values matching R (of 16)", lambda r: _f(r, "values_matching_R"), lambda v: v / 16, "16"),
    "multiplex_drlumi": ("fraction within 20% of xPONENT", lambda r: _f(r, "within_20pct"), lambda v: v, "1"),
    "gel_gelgenie": ("fraction of bands within 10% of true size", lambda r: _f(r, "within_10pct"), lambda v: v, "1"),
    "bulkrna_pasilla": ("genes at FDR 0.1", lambda r: _f(r, "padj01"), lambda v: 1 - abs(v - 1069) / 1069,
                        "1069 (DESeq2 vignette)"),
    "proteomics_hye": ("worst species median log2 error", _species_err, lambda v: 1 - (2 ** v - 1), "0"),
    "zstack_bbbc024": ("F1 at IoU 0.5", lambda r: _f(r, "f1_iou50_pooled"), lambda v: v, "1"),
    "calcium_neurofinder": ("recall of annotated cells", lambda r: _f(r, "recall"), lambda v: v, "1"),
    "scrna": ("ARI vs the authors' cell types", None, lambda v: v, "1"),
    "seaad": ("median relative error of NeuN+ density vs HALO", None, lambda v: 1 - v, "0"),
    "flow": ("mean gating F1 vs manual gates", None, lambda v: v, "1"),
    "elisa": ("median relative error of concentrations", None, lambda v: 1 - v, "0"),
}


# ------------------------------------------------------------------------------------------------ tasks and jobs
def task_dir(s, t):
    return {"public": lambda: PA2 / "tasks" / t, "scrna": lambda: D / f"task_scrna_{t}",
            "flow": lambda: D / "task_hsct", "elisa": lambda: D / "task_elisa" / t,
            "seaad": lambda: D / f"task_seaad_{t}_NEUN"}[s]()


def jobs():
    phases = [("public", PUBLIC), ("scrna", SCRNA), ("flow+elisa", [("flow", "hsct")] + [("elisa", p) for p in ELISA]),
              ("seaad", DONORS)]
    out = []
    for phase, tasks in phases:
        for rep in REPS:                       # every task once (each arm) before any task twice
            for t in tasks:
                s, t = (t if isinstance(t, tuple) else (phase, t))
                for arm in ARMS:
                    heavy = s in ("scrna", "seaad") or t in HEAVY_PUBLIC
                    limit = 6000 if s == "public" else (3000 if arm == "ba" else 2700)
                    out.append({"arm": arm, "set": s, "task": t, "rep": rep, "heavy": heavy, "limit": limit,
                                "phase": phase})
    return out


def run_dir(arm, s, t, rep):
    return RUNS / arm / s / t / f"r{rep}"


def cc_dir(s, t, rep):
    R = ROOT / "eval/results"
    if s == "public":
        return PA2 / "runs/cc" / t / f"r{rep}"
    if s == "scrna":
        return R / "2026-12-04-confirmatory-r3/cc/scrna" / f"claude_{t}_r{rep}"
    if s == "seaad":
        base = R / "2026-12-03-confirmatory-r2/cc/seaad"
        hit = [p for p in (base / f"claude_{t}_r{rep}", base / f"claude_{t}_NEUN_r{rep}") if p.exists()]
        return hit[0] if hit else base / f"claude_{t}_r{rep}"
    if s == "flow":
        return R / "2026-11-27-claude-code-flow/flow" / f"claude_hsct_r{rep}"
    return R / "2026-11-21-claude-code/elisa" / f"claude_{t}_r{rep}"


def log(msg):
    print(f"{time.strftime('%F %T')} {msg}", flush=True)


# ------------------------------------------------------------------------------------------------ scoring
_P2 = None


def _p2():
    global _P2
    if _P2 is None:
        import public_agent_suite2 as P2
        _P2 = P2
    return _P2


def raw_score(s, t, run):
    """(raw value or None when the scored output is missing, extra fields)"""
    run = Path(run)
    if s == "public":
        try:
            r = _p2().SCORERS[t](run)
        except Exception as e:  # noqa: BLE001 - a broken output is a result
            return None, {"score_error": f"{type(e).__name__}: {e}"[:300]}
        r = r or {}
        extra = {k: v for k, v in r.items() if isinstance(v, (int, float, str, bool)) and k != "run"}
        try:
            v = ACC[t][1](r)
        except (TypeError, KeyError, ValueError):
            v = None
        return v, extra
    if s == "scrna":
        if not (run / "cell_labels.csv").exists():
            return None, {}
        import confirmatory_stats as CS
        return CS.score_scrna(run, t), {}
    if s == "seaad":
        import score_seaad_neun as sn
        try:
            rec, _ = sn.one(D / f"labels/seaad_{t}_NEUN.csv", run)
        except Exception as e:  # noqa: BLE001
            return None, {"score_error": f"{type(e).__name__}: {e}"[:300]}
        v = rec.get("median_rel_err")
        if v is None or v != v or rec.get("missing_layers"):
            return None, {"missing_layers": rec.get("missing_layers"), "why": rec.get("why")}
        return float(v), {"mae_per_mm2": rec.get("mae_per_mm2")}
    if s == "flow":
        p = subprocess.run([str(SB_ROOT / ".venv/bin/python"), "baselines/score.py", "--labels",
                            str(D / "labels/hsct_labels.csv"), "--run", str(run)], cwd=str(SB_ROOT),
                           capture_output=True, text=True)
        try:
            r = json.loads(p.stdout)
        except json.JSONDecodeError:
            return None, {}
        f1 = r.get("mean_gating_f1")
        return (None if f1 is None else float(f1)), {"summary_mae_pp": r.get("summary_mae_pp")}
    # elisa
    import pandas as pd
    import run_elisa as R
    i = int(t[-1])
    plant = R.PLANTS[i % len(R.PLANTS)]
    try:
        r = R.score(str(run), pd.read_csv(D / "task_elisa" / f"{t}_truth.csv"), plant)
    except Exception as e:  # noqa: BLE001
        return None, {"score_error": f"{type(e).__name__}: {e}"[:300]}
    v = r.get("median_rel_err")
    return (None if v is None else float(v)), {"numbers_outside_range": r.get("numbers_outside_range"),
                                               "in_range_quantified": r.get("in_range_quantified")}


def accuracy(s, t, raw):
    key = t if s == "public" else s
    if raw is None:
        return 0.0
    try:
        return clip01(ACC[key][2](raw))
    except (TypeError, ValueError, OverflowError):
        return 0.0


def finished_of(run):
    m = Path(run) / "meta.json"
    if not m.exists():
        return False
    try:
        d = json.loads(m.read_text())
    except json.JSONDecodeError:
        return False
    if "finished" in d:
        return bool(d["finished"])
    if "status" in d:
        return d["status"] == "finished"
    return True                                  # Claude Code's meta holds only wall_s: it ended


def score_run(arm, s, t, rep, run, rc=None, wall=None):
    raw, extra = raw_score(s, t, run)
    status = "ok" if raw is not None else ("timeout" if rc == "timeout" else "failed")
    rec = {"arm": arm, "set": s, "task": t, "rep": rep, "raw": raw, "accuracy": accuracy(s, t, raw), "status": status,
           "finished": finished_of(run), "rc": rc, "wall_s": wall, "extra": extra}
    return rec


def prune(run):
    """input copies and large intermediates (after scoring): files over 30 MB, images and arrays the runs copied"""
    for f in Path(run).rglob("*"):
        try:
            if f.is_file() and (f.stat().st_size > 30e6 or f.suffix.lower() in
                                (".h5ad", ".tif", ".tiff", ".npy", ".npz", ".pkl", ".parquet", ".fcs", ".zarr", ".bmp")):
                f.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------------------------------------ running
def endpoint_up():
    import urllib.request
    url = os.environ.get("BENCHANALYST_BASE_URL", "").rstrip("/") + "/models"
    hdr = {"Authorization": f"Bearer {os.environ.get('BENCHANALYST_API_KEY', 'none')}"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=8) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


STOP = threading.Event()


def wait_endpoint(limit_s=7200):
    waited = 0
    while not endpoint_up():
        if waited >= limit_s:
            log(f"endpoint down for {limit_s} s: stopping the queue")
            STOP.set()
            return False
        if waited == 0:
            log("endpoint not answering; holding")
        time.sleep(30)
        waited += 30
    if waited:
        log(f"endpoint back after {waited} s")
    return True


def conn_failed(run):
    """eval/conn_guard.sh's rule: the run stopped on a connection error to the model server"""
    m, r = Path(run) / "meta.json", Path(run) / "report.md"
    if m.exists() and re.search(r"APIConnectionError|OpenAIConnectionError", m.read_text(errors="replace")):
        return True
    if r.exists() and "ConnectionError" in r.read_text(errors="replace")[:200]:
        return True
    # the sandbox dies with a traceback on stdout and writes neither file (2026-12-06 04:12: the tunnel restart ended
    # SB calcium r1 this way and it was scored as a failure); read the end of the run's own log too
    log_f = Path(run).parent / f"{Path(run).name}.log"
    if log_f.exists():
        with open(log_f, "rb") as fh:
            fh.seek(max(0, log_f.stat().st_size - 4000))
            tail = fh.read().decode(errors="replace")
        return bool(re.search(r"(openai\.)?APIConnectionError|httpx\.(ConnectError|RemoteProtocolError|ReadError)", tail))
    return False


def command(job, run):
    arm, rep = job["arm"], job["rep"]
    task = str(task_dir(job["set"], job["task"]))
    url, model = os.environ["BENCHANALYST_BASE_URL"], os.environ["BENCHANALYST_MODEL"]
    if arm == "ba":
        env = dict(os.environ, BENCHANALYST_SEED=str(1000 + rep), BENCHANALYST_TEMPERATURE="0.7",
                   BENCHANALYST_TOP_P="0.8", PYTHONPATH=str(BA_ROOT))
        return [str(BA_ROOT / ".venv/bin/benchanalyst"), "analyze", task, "--out", str(run)], env, BA_ROOT
    if arm == "sb":
        return ([str(SB_ROOT / ".venv/bin/python"), "baselines/ada_agent.py", "--task", task, "--out", str(run),
                 "--base-url", url, "--model", model, "--temperature", "0.7", "--top-p", "0.8", "--seed", str(1000 + rep)],
                dict(os.environ), SB_ROOT)
    return ([str(BV / "bin/python"), "baselines/run_biomni.py", "--task", task, "--out", str(run), "--model", model,
             "--base-url", url, "--timeout", "600"], dict(os.environ), SB_ROOT)


def attempt(job):
    run = run_dir(job["arm"], job["set"], job["task"], job["rep"])
    if run.exists():
        shutil.rmtree(run)
    run.parent.mkdir(parents=True, exist_ok=True)
    cmd, env, cwd = command(job, run)
    t0 = time.time()
    with open(run.parent / f"r{job['rep']}.log", "w") as lf:
        p = subprocess.Popen(cmd, env=env, cwd=str(cwd), stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=job["limit"])
        except subprocess.TimeoutExpired:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(p.pid, sig)
                except (ProcessLookupError, PermissionError):
                    # macOS answers EPERM when the group's only members left are zombies (2026-12-06 06:40: this
                    # crashed BI wb r2's job at its 6,000 s limit and left it unscored); either way it has ended
                    break
                time.sleep(15)
            p.wait()
            rc = "timeout"
    wall = round(time.time() - t0, 1)
    run.mkdir(parents=True, exist_ok=True)
    meta = run / "meta.json"
    if not meta.exists():
        meta.write_text(json.dumps({"finished": False, "reason": "time_limit" if rc == "timeout" else f"exit {rc}",
                                    "wall_s": wall, "written_by": "qwen4_matrix.py"}))
    return run, rc, wall


TRIAGE_COLS = ["time", "task_set", "task", "seed", "ba_accuracy", "ba_status", "best_other_system",
               "best_other_accuracy", "run_dir", "detail"]
_tlock = threading.Lock()


def _others_best(s, t):
    """best mean accuracy over the other systems' runs scored so far (Claude Code's reused runs always count)"""
    best = (None, -1.0)
    for arm in ("sb", "bi", "cc"):
        accs = []
        for rep in REPS:
            if arm == "cc":
                run = cc_dir(s, t, rep)
                if not run.exists():
                    continue
                accs.append(cc_score(s, t, rep)["accuracy"])
            else:
                f = run_dir(arm, s, t, rep) / "score.json"
                if f.exists():
                    accs.append(json.loads(f.read_text())["accuracy"])
        if accs and sum(accs) / len(accs) > best[1]:
            best = (SYS[arm], sum(accs) / len(accs))
    return best


def _detail(run, rec):
    """the run's last error, or the analysis step whose output was scored"""
    run = Path(run)
    meta = {}
    try:
        meta = json.loads((run / "meta.json").read_text())
    except (OSError, json.JSONDecodeError):
        pass
    traj = run / "trajectory.jsonl"
    events = []
    if traj.exists():
        for line in traj.read_text(errors="replace").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    calls = {}
    for e in events:
        tc = e.get("tool_calls")
        for c in tc if isinstance(tc, list) else []:
            if isinstance(c, dict):
                calls[c.get("id")] = c.get("function", {})
    if rec["status"] != "ok":
        errs = [e for e in events if e.get("event") == "tool" and e.get("is_error")]
        last = f"; last tool error {errs[-1].get('name')}: {str(errs[-1].get('result'))[:160]}" if errs else ""
        if not errs:
            logf = run.parent / f"{run.name}.log"
            lines = [ln for ln in logf.read_text(errors="replace").splitlines() if re.search(r"Error|error|Traceback", ln)] \
                if logf.exists() else []
            last = f"; log: {lines[-1][:200]}" if lines else ""
        return f"reason {meta.get('reason')}, turns {meta.get('turns')}{last}"
    outs = [o for o in (meta.get("outputs") or []) if isinstance(o, str)]
    step = None
    for e in events:
        if e.get("event") != "tool" or e.get("is_error"):
            continue
        txt = str(e.get("result"))[:4000]
        if any(o in txt for o in outs):
            step = e.get("name")
    args = ""
    if step:
        for c in calls.values():
            if c.get("name") == step:
                args = str(c.get("arguments"))[:160]
    return f"scored output {', '.join(sorted(set(outs))) or '?'} written by {step or '?'} {args}".strip()


def triage(job, run, rec):
    if job["arm"] != "ba":
        return
    other, acc = _others_best(job["set"], job["task"])
    if rec["status"] == "ok" and (other is None or rec["accuracy"] >= acc - 0.02):
        return
    row = {"time": time.strftime("%F %T"), "task_set": job["set"], "task": job["task"], "seed": 1000 + job["rep"],
           "ba_accuracy": round(rec["accuracy"], 4), "ba_status": rec["status"], "best_other_system": other,
           "best_other_accuracy": None if other is None else round(acc, 4), "run_dir": str(run),
           "detail": _detail(run, rec).replace("\n", " ")}
    import csv
    with _tlock:
        f = OUT / "triage.csv"
        new = not f.exists()
        with open(f, "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=TRIAGE_COLS)
            if new:
                w.writeheader()
            w.writerow(row)


DISABLED = set()


def do_job(job):
    run = run_dir(job["arm"], job["set"], job["task"], job["rep"])
    if (run / "score.json").exists():
        return
    for k in range(3):
        if not wait_endpoint():
            return
        log(f"start {job['arm']} {job['set']} {job['task']} r{job['rep']}")
        run, rc, wall = attempt(job)
        if conn_failed(run):
            dest = RUNS / "infra_failed_conn" / job["arm"] / job["set"] / job["task"]
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(run), str(dest / f"r{job['rep']}.{int(time.time())}"))
            log(f"infrastructure failure set aside: {job['arm']} {job['set']} {job['task']} r{job['rep']}")
            continue
        rec = score_run(job["arm"], job["set"], job["task"], job["rep"], run, rc, wall)
        (run / "score.json").write_text(json.dumps(rec, default=str))
        prune(run)
        log(f"done {job['arm']} {job['set']} {job['task']} r{job['rep']} rc={rc} {wall} s: {rec['status']} "
            f"accuracy {rec['accuracy']:.3f}")
        try:
            triage(job, run, rec)
        except Exception as e:  # noqa: BLE001 - the triage note must not stop the queue
            log(f"triage note failed: {type(e).__name__}: {e}")
        if job["arm"] not in PREFLIGHT_DONE:
            PREFLIGHT_DONE.add(job["arm"])
            if wall < 60 and rec["raw"] is None:
                DISABLED.add(job["arm"])
                log(f"PREFLIGHT: the first {job['arm']} run ended in {wall} s without output; arm {job['arm']} "
                    f"stopped (look at {run.parent / ('r%d.log' % job['rep'])})")
        return
    log(f"gave up after 3 infrastructure failures: {job['arm']} {job['set']} {job['task']} r{job['rep']}")


PREFLIGHT_DONE = set()


def heavy_cap():
    """the CPU-heavy cap, re-read on every pick: OUT/heavy_slots (one integer) overrides it without a restart"""
    try:
        return max(0, int((OUT / HEAVY_FILE).read_text().strip()))
    except (OSError, ValueError):
        return HEAVY_SLOTS


EVENT = re.compile(r"^\S+ \S+ (start|done|infrastructure failure set aside:|gave up after 3 infrastructure failures:|"
                   r"scored by rescue_eperm:) ?(\w+) (\w+) (\S+) r(\d)")


def in_flight():
    """the runs whose last event in runs.log is a start, since the most recent driver began (its "queue:" line)"""
    lines = (OUT / "runs.log").read_text(errors="replace").splitlines()
    starts = [i for i, ln in enumerate(lines) if " queue: " in ln and "runs pending" in ln and "heavy-only" not in ln]
    last = {}
    for ln in lines[starts[0] if starts else 0:]:
        m = EVENT.match(ln)
        if m:
            last[(m[2], m[3], m[4], int(m[5]))] = m[1]
        e = re.search(r"ERROR in (\{.*?\}):", ln)
        if e:
            j = ast.literal_eval(e[1])
            last[(j["arm"], j["set"], j["task"], j["rep"])] = "error"
    return {k for k, v in last.items() if v == "start"}


def run_queue():
    OUT.mkdir(parents=True, exist_ok=True)
    pending = [j for j in jobs() if not (run_dir(j["arm"], j["set"], j["task"], j["rep"]) / "score.json").exists()]
    if HEAVY_ONLY:
        pending = [j for j in pending if j["heavy"]]
    for arm in ARMS:                            # resumed: an arm with finished runs needs no pre-flight
        if any(run_dir(arm, j["set"], j["task"], j["rep"]).joinpath("score.json").exists() for j in jobs()):
            PREFLIGHT_DONE.add(arm)
    log(f"{'heavy-only ' if HEAVY_ONLY else ''}queue: {len(pending)} runs pending; cutoff {CUTOFF}; {SLOTS} slots, {heavy_cap()} CPU-heavy")
    cond = threading.Condition()
    state = {"heavy": 0, "phase_left": {}}
    for j in pending:
        state["phase_left"][j["phase"]] = state["phase_left"].get(j["phase"], 0) + 1

    def take():
        with cond:
            while True:
                if STOP.is_set() or datetime.datetime.now() >= CUTOFF:
                    return None
                live = [j for j in pending if j["arm"] not in DISABLED]
                if not live:
                    return None
                if HEAVY_ONLY:
                    busy = in_flight()
                    if TOTAL and len(busy) >= TOTAL:
                        cond.wait(30)
                        continue
                    for j in [j for j in live if (j["arm"], j["set"], j["task"], j["rep"]) in busy
                              or (run_dir(j["arm"], j["set"], j["task"], j["rep"]) / "score.json").exists()]:
                        pending.remove(j)       # the other driver has it, or has finished it
                        live.remove(j)
                for j in live:
                    if not j["heavy"] or state["heavy"] < heavy_cap():
                        pending.remove(j)
                        state["heavy"] += j["heavy"]
                        return j
                cond.wait(30)

    def release(j):
        with cond:
            state["heavy"] -= j["heavy"]
            state["phase_left"][j["phase"]] -= 1
            if state["phase_left"][j["phase"]] == 0:
                log(f"PHASE DONE: {j['phase']}")
                write_status(f"phase {j['phase']} done")
            cond.notify_all()

    def worker():
        while True:
            j = take()
            if j is None:
                return
            try:
                do_job(j)
            except Exception as e:  # noqa: BLE001 - one broken run must not stop the queue
                log(f"ERROR in {j}: {type(e).__name__}: {e}")
            finally:
                release(j)

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(SLOTS)]
    for t in ts:
        t.start()
        time.sleep(20)                          # stagger the starts
    for t in ts:
        t.join()
    left = [j for j in pending if j["arm"] not in DISABLED]
    why = "cutoff reached" if datetime.datetime.now() >= CUTOFF else ("endpoint down" if STOP.is_set() else "queue empty")
    log(f"queue ended ({why}); {len(left)} runs not started; disabled arms: {sorted(DISABLED) or 'none'}")
    write_status(f"runs ended ({why}); {len(left)} not started")


def write_status(msg):
    n = {a: 0 for a in ARMS}
    for j in jobs():
        if (run_dir(j["arm"], j["set"], j["task"], j["rep"]) / "score.json").exists():
            n[j["arm"]] += 1
    tot = len(jobs()) // len(ARMS)
    line = f"{time.strftime('%F %T')} {msg}; scored runs BA {n['ba']}/{tot}, SB {n['sb']}/{tot}, BI {n['bi']}/{tot}"
    (ROOT / "eval/results/2026-12-06-qwen4-matrix.status").write_text(line + "\n")
    log("STATUS: " + line)


# ------------------------------------------------------------------------------------------------ collect
_CC = {}


def cc_score(s, t, rep):
    key = (s, t, rep)
    if key not in _CC:
        cache = OUT / "cc_scores.json"
        disk = json.loads(cache.read_text()) if cache.exists() else {}
        k = f"{s}|{t}|{rep}"
        if k in disk:
            _CC[key] = disk[k]
        else:
            run = cc_dir(s, t, rep)
            rec = score_run("cc", s, t, rep, run)
            if not run.exists():
                rec["status"] = "missing"
            _CC[key] = rec
            disk[k] = rec
            OUT.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(disk, default=str))
    return _CC[key]


def collect():
    import csv
    rows = []

    def add(arm, s, t, rep, rec, run):
        key = t if s == "public" else s
        name, fam = TYPE[key]
        rows.append({"assay": name, "family": fam, "task_set": s, "task": t, "system": SYS[arm],
                     "version": BA_TAG if arm == "ba" else {"sb": "eval-v1.1 ada_agent.py", "bi": "biomni 0.0.8",
                                                             "cc": "Claude Code (eval-v1.1 runner)"}[arm],
                     "model": MODEL[arm], "run": rep, "status": rec["status"], "finished": rec.get("finished"),
                     "metric": ACC[key][0], "value": rec["raw"], "accuracy": rec["accuracy"],
                     "higher_is_better": True, "reference": ACC[key][3], "source": str(run)})

    seen = set()
    for j in jobs():
        key = (j["set"], j["task"], j["rep"])
        run = run_dir(j["arm"], *key)
        f = run / "score.json"
        if f.exists():
            add(j["arm"], *key, json.loads(f.read_text()), run)
        infra = RUNS / "infra_failed_conn" / j["arm"] / j["set"] / j["task"]
        for p in sorted(infra.glob(f"r{j['rep']}.*")) if infra.exists() else []:
            add(j["arm"], *key, {"status": "infra", "raw": None, "accuracy": None, "finished": False}, p)
        if key not in seen:
            seen.add(key)
            rec = cc_score(*key)
            if rec["status"] != "missing":
                add("cc", *key, rec, cc_dir(*key))
    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["assay", "family", "task_set", "task", "system", "version", "model", "run", "status", "finished", "metric",
            "value", "accuracy", "higher_is_better", "reference", "source"]
    with open(OUT / "long.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {OUT / 'long.csv'}")
    return rows


def status():
    tot = {}
    for j in jobs():
        k = (j["phase"], j["arm"])
        d = tot.setdefault(k, [0, 0])
        d[1] += 1
        d[0] += (run_dir(j["arm"], j["set"], j["task"], j["rep"]) / "score.json").exists()
    for (ph, arm), (a, b) in tot.items():
        print(f"{ph:11s} {arm}: {a}/{b}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "collect", "status", "list"])
    a = ap.parse_args()
    if a.cmd == "run":
        run_queue()
    elif a.cmd == "collect":
        collect()
    elif a.cmd == "status":
        status()
    else:
        for j in jobs():
            print(j["phase"], j["arm"], j["set"], j["task"], j["rep"], "heavy" if j["heavy"] else "", task_dir(j["set"], j["task"]))


if __name__ == "__main__":
    main()
