"""Shared paths and helpers for the held-out recent-paper tasks (eval/heldout/README.md).

Layout (outside the repository, like eval/recent_papers):
  $RP_SCRATCH/raw_heldout/<task>/      downloads (untrusted data, one folder per task)
  $RP_SCRATCH/tasks_heldout/<task>/    the task folder handed to the agent (data + task.md, no expected values)
  $RP_SCRATCH/module_heldout/<task>/   the module-only run (assay module called directly)
  eval/heldout/results/<task>_<label>.json   per-run scores
"""

import hashlib
import json
import math
import os
import urllib.request
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RESULTS = HERE / "results"
PMC_BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"


def dirs(task):
    return SCR / "raw_heldout" / task, SCR / "tasks_heldout" / task, SCR / "module_heldout" / task


def fetch_pmc(pmcid, names, dest):
    """Download files of a PMC open-access article (pmcid like 'PMC11003625.1') from the public AWS bucket,
    checking each file's md5 against the article's metadata. Returns {name: path}."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    meta = json.loads(urllib.request.urlopen(f"{PMC_BUCKET}/{pmcid}/{pmcid}.json", timeout=60).read())
    md5 = {}
    for u in meta.get("media_urls", []) + [meta.get("text_url", "")]:
        if "?md5=" in u:
            k, m = u.split("?md5=")
            md5[k.rsplit("/", 1)[1]] = m
    out = {}
    for n in names:
        p = dest / n
        if not (p.exists() and hashlib.md5(p.read_bytes()).hexdigest() == md5.get(n)):
            data = urllib.request.urlopen(f"{PMC_BUCKET}/{pmcid}/{n}", timeout=300).read()
            if n in md5 and hashlib.md5(data).hexdigest() != md5[n]:
                raise RuntimeError(f"md5 mismatch for {pmcid}/{n}")
            p.write_bytes(data)
        out[n] = p
    (dest / "source.json").write_text(json.dumps({"pmcid": pmcid, "doi": meta.get("doi"), "citation": meta.get("citation"),
                                                  "license": meta.get("license_code"),
                                                  "files": {n: md5.get(n) for n in names}}, indent=1))
    return out


def read_out(run, name):
    """A run's output CSV by exact name, else by case-insensitive stem; None when missing."""
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).rglob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    try:
        return pd.read_csv(p)
    except Exception:
        return None


def num(x):
    try:
        v = float(str(x).strip().rstrip("%"))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def cols(df):
    """{lower-case column name: column} for loose column lookup."""
    return {str(c).strip().lower(): c for c in df.columns}


def save(task, label, res):
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{task}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("task", "label", "accuracy")}, indent=1))
    for q in res["quantities"]:
        tag = "n/a" if q["ok"] is None else ("OK " if q["ok"] else "BAD")
        print(f"  {tag} {q['quantity']}: ref {q['reference']} got {q.get('got')}")
    return res
