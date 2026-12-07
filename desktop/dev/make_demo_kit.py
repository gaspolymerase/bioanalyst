"""Build the poster demo kit: four published datasets, their finished analyses and the code, to run on another laptop.

    .venv/bin/python desktop/dev/make_demo_kit.py build      # data folders, code snapshot, kit scripts
    .venv/bin/python desktop/dev/make_demo_kit.py prerun     # the four analyses, through the app (model needed)
    .venv/bin/python desktop/dev/make_demo_kit.py pack       # relative links, then benchanalyst-demo.zip

The kit (~/Code/cs2680-scratch/benchanalyst-demo):
    data/1-flow-cytometry   FlowCAP-I HSCT (Aghaeepour 2013), 4 mice, plus subject_13.fcs: a copy of subject_06.fcs
                            planted for the demo (two files that are one acquisition; the verifier flags them)
    data/2-dose-response    GDSC2 CellTiter-Glo plate 2956, DEL cells (IC50s)
    data/3-qpcr             Yuan et al. 2006, MT7 vs UBQ in Arabidopsis (ddCt, efficiency)
    data/4-western-blot     LI-COR Odyssey cleaved PARP with REVERT total protein
    data/5-scrna            CELLxGENE paediatric BAL, cystic fibrosis vs controls (cell types, proportions)
    home/                   the app's data folder: the finished analyses are linked from here (relative links)
    benchanalyst-code.tar.gz  the code at this commit (benchanalyst/, desktop/ui, pyproject.toml, uv.lock, deploy/)
    setup.sh, start.sh, relocate.py, README.md   (written from desktop/dev/demo_kit/)
Each folder's own files come from ~/Code/cs2680-scratch/demo-real (make_demo_real.py), with SOURCE.md (source,
licence, citation). Expected values stay out of the kit. The analyses land in each folder's BenchAnalyst/runs/, as the
app stores them, so copying the kit carries them.
"""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCR = Path.home() / "Code/cs2680-scratch"
KIT = SCR / "benchanalyst-demo"
SRC = SCR / "demo-real"
FOLDERS = {"1-flow-cytometry": "01-flow-hsct", "2-dose-response": "03-platereader-gdsc2", "3-qpcr": "04-qpcr-yuan2006",
           "4-western-blot": "05-westernblot-licor", "5-scrna": "08-scrna-bal-lung"}
PORT = 8791
URL = f"http://127.0.0.1:{PORT}"


def build():
    (KIT / "data").mkdir(parents=True, exist_ok=True)
    (KIT / "home").mkdir(exist_ok=True)
    for name, src in FOLDERS.items():
        d = KIT / "data" / name
        if not d.exists():
            shutil.copytree(SRC / src, d, ignore=shutil.ignore_patterns("BenchAnalyst"))
    dup = KIT / "data/1-flow-cytometry/subject_13.fcs"
    if not dup.exists():
        shutil.copy2(KIT / "data/1-flow-cytometry/subject_06.fcs", dup)
    subprocess.run(["git", "archive", "--format=tar.gz", "-o", str(KIT / "benchanalyst-code.tar.gz"), "HEAD",
                    "project/benchanalyst", "project/desktop/ui", "project/pyproject.toml", "project/uv.lock",
                    "project/deploy/cluster", "project/deploy/cluster_env.sh", "project/README.md"],
                   cwd=ROOT.parent, check=True)
    for f in (ROOT / "desktop/dev/demo_kit").iterdir():
        if f.suffix == ".command":
            continue                                # the double-click files sit beside the zip, not in it
        shutil.copy2(f, KIT / f.name)
        if f.suffix == ".sh":
            os.chmod(KIT / f.name, 0o755)
    (KIT / "home/.kit_root").write_text(str(KIT))
    (KIT / "BUILD_ROOT").write_text(str(KIT))     # relocate.py also re-points analyses added by a later kit update
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    (KIT / "VERSION").write_text(f"{sha} {time.strftime('%Y-%m-%d %H:%M')}\n")
    print("built", KIT)


def api(method, path, body=None, timeout=60):
    req = urllib.request.Request(URL + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


def prerun():
    env = dict(os.environ)
    srv = subprocess.Popen([str(ROOT / ".venv/bin/benchanalyst"), "web", "--home", str(KIT / "home"), "--port", str(PORT)],
                           env=env, stdout=open(KIT / "home/prerun-server.log", "a"), stderr=subprocess.STDOUT,
                           start_new_session=True)
    try:
        for _ in range(60):
            try:
                api("GET", "/api/projects")
                break
            except OSError:
                time.sleep(1)
        projects = api("GET", "/api/projects")["projects"]
        p = next((x for x in projects if Path(x.get("path", "")) == KIT / "data"), None) or \
            api("POST", "/api/projects", {"path": str(KIT / "data"), "name": "BenchAnalyst demo (published data)"})
        rid = p["id"]
        for e in api("GET", f"/api/projects/{rid}")["experiments"]:
            api("GET", f"/api/library/experiments/{e['id']}/log")     # links the analyses already in its folder
        exps = api("GET", f"/api/projects/{rid}")["experiments"]
        started = {}
        for e in sorted(exps, key=lambda e: e["relpath"]):
            if (e.get("latest") or {}).get("status") == "finished":
                print("already analysed:", e["relpath"])
                continue
            r = api("POST", f"/api/library/experiments/{e['id']}/runs",
                    {"title": e["name"], "settings": {"agent.ask_questions": False, "agent.custom_steps": "on"}})
            started[r["id"]] = e["relpath"]
            print("started", e["relpath"], r["id"], flush=True)
            time.sleep(10)
        while started:
            time.sleep(30)
            jobs = {j["id"]: j for j in api("GET", "/api/runs")["jobs"]}
            for jid in list(started):
                st = (jobs.get(jid) or {}).get("status")
                if st not in ("running", "queued", None) or jid not in jobs:
                    print(time.strftime("%T"), started.pop(jid), jid, st, flush=True)
    finally:
        os.killpg(srv.pid, 15)


def pack():
    runs = KIT / "home/runs"
    for link in runs.iterdir() if runs.is_dir() else []:
        if link.is_symlink():
            target = Path(os.readlink(link))
            if target.is_absolute():
                rel = os.path.relpath(target, runs)
                link.unlink()
                link.symlink_to(rel, target_is_directory=True)
    for f in ("library.json", "prerun-server.log"):
        (KIT / "home" / f).unlink(missing_ok=True)      # the project is registered again where the kit lands
    out = SCR / "benchanalyst-demo.zip"
    out.unlink(missing_ok=True)
    subprocess.run(["zip", "-qry", str(out), KIT.name, "-x", "*/.DS_Store", "*/benchanalyst/*"], cwd=SCR, check=True)
    print(out, round(out.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    {"build": build, "prerun": prerun, "pack": pack}[sys.argv[1]]()
