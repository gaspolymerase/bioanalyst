"""The environment record (environment.py): the fingerprint, the lock match, environment.json and the lock store, the
methods text from the record, replay checks (warn, refuse, override) in reproduce.py, regate and workflow replays,
pinned backends in new runs, the workflow package's manifest, and the CLI. Nothing here changes the real venv or the
real lock: mismatches are simulated with a fake lock and patched metadata."""

import copy
import hashlib
import json
import platform
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from benchanalyst import cli
from benchanalyst import environment as env
from benchanalyst import methods as methods_mod
from benchanalyst import revise as rev
from benchanalyst import tools as T
from benchanalyst import workflow_pkg as pkg
from benchanalyst import workflows as wf_mod
from benchanalyst.agent import AgentConfig, analyze
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_lab import _gating, _wait

REAL_LOCK = Path(__file__).resolve().parents[1] / "uv.lock"

FAKE_LOCK = """version = 1
revision = 3
requires-python = ">=3.10"

[[package]]
name = "benchanalyst"
version = "0.1.0"
source = { editable = "." }
dependencies = [
    { name = "alpha" },
    { name = "winonly", marker = "sys_platform == 'win32'" },
]

[package.optional-dependencies]
extra1 = [
    { name = "gamma" },
]

[[package]]
name = "alpha"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
dependencies = [
    { name = "beta", extra = ["fast"] },
]

[[package]]
name = "beta"
version = "2.0"
source = { registry = "https://pypi.org/simple" }

[package.optional-dependencies]
fast = [
    { name = "delta" },
]

[[package]]
name = "delta"
version = "4.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "gamma"
version = "3.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "winonly"
version = "9.9"
source = { registry = "https://pypi.org/simple" }
"""


def _fake_lock(tmp_path):
    p = tmp_path / "fakeproj" / "uv.lock"
    p.parent.mkdir(parents=True)
    p.write_text(FAKE_LOCK)
    (p.parent / "pyproject.toml").write_text('[project]\nname = "benchanalyst"\nversion = "0.1.0"\n')
    return p


def _flow_run(flow_dir, out, settings=None, ask=None, interactive=False):
    cfg = AgentConfig(max_turns=20, settings=settings or {}, interactive=interactive)
    return analyze(flow_dir.path, out, cfg, client=ScriptedClient(_gating(review=False)), ask_handler=ask)


def _tamper(run_dir, fn):
    p = Path(run_dir) / "environment.json"
    rec = json.loads(p.read_text())
    fn(rec)
    p.write_text(json.dumps(rec))
    return rec


# ------------------------------------------------------------------ the fingerprint
def test_fingerprint_fields_and_short_form():
    fp = env.fingerprint()
    assert fp["python"]["version"] == platform.python_version()
    assert fp["python"]["implementation"] == platform.python_implementation()
    assert fp["platform"]["machine"] == platform.machine()
    assert fp["benchanalyst"]["version"]
    assert fp["benchanalyst"]["commit"] is None or len(fp["benchanalyst"]["commit"]) == 40
    assert fp["lock"]["sha256"] == hashlib.sha256(REAL_LOCK.read_bytes()).hexdigest()
    inst = fp["installed"]
    assert "numpy" in inst and fp["installed_sha256"] == hashlib.sha256(
        "\n".join(f"{n}=={v}" for n, v in sorted(inst.items())).encode()).hexdigest()
    assert isinstance(fp["matches_lock"], bool)
    assert fp["matches_lock"] == (not fp["lock_mismatches"])
    assert {"scrna.clustering", "ihc.cellpose", "ihc.stardist", "torch", "celltypist"} <= set(fp["backends"])
    assert fp["backends"]["scrna.clustering"]["value"] in ("leiden", "louvain")
    assert set(fp["extras"]) >= {"scrna", "leiden", "web"}
    s = env.short({**fp, "backends_used": {"scrna.clustering": {"value": "leiden"}}})
    assert s == {"lock_sha256": fp["lock"]["sha256"], "installed_sha256": fp["installed_sha256"],
                 "matches_lock": fp["matches_lock"], "backends": {"scrna.clustering": "leiden"},
                 "python": fp["python"]["version"], "benchanalyst": (fp["benchanalyst"]["commit"] or "")[:12]
                 or fp["benchanalyst"]["version"]}
    # cached: the second fingerprint reads nothing again and agrees
    assert env.fingerprint()["installed_sha256"] == fp["installed_sha256"]


def test_lock_match_and_mismatch_with_a_fake_lock(tmp_path, monkeypatch):
    lock = env.lock_info(_fake_lock(tmp_path))
    # the platform's set: winonly (win32 marker) is out; beta's "fast" extra brings delta; all extras bring gamma
    assert lock["expected"] == {"benchanalyst": "0.1.0", "alpha": "1.0", "beta": "2.0", "delta": "4.0", "gamma": "3.0"} \
        or sys.platform == "win32"
    good = {"benchanalyst": "0.1.0", "alpha": "1.0", "beta": "2.0", "delta": "4.0", "gamma": "3.0", "pip": "24.0"}
    assert env.lock_match(lock, good) == (True, {})
    bad = dict(good, alpha="1.1", zzz="0.1")
    del bad["gamma"]
    ok, mism = env.lock_match(lock, bad)
    assert not ok
    assert mism["version"] == [{"name": "alpha", "locked": "1.0", "installed": "1.1"}]
    assert mism["missing"] == [{"name": "gamma", "locked": "3.0"}]
    assert mism["not_in_lock"] == [{"name": "zzz", "installed": "0.1", "in_lock": False}]
    assert env.extras_present(lock, bad) == {"extra1": False}
    # the fingerprint reads the lock BENCHANALYST_LOCK names and the (patched) installed set
    monkeypatch.setenv("BENCHANALYST_LOCK", str(tmp_path / "fakeproj" / "uv.lock"))
    monkeypatch.setattr(env, "installed", lambda: dict(bad))
    fp = env.fingerprint()
    assert fp["lock"]["sha256"] == hashlib.sha256(FAKE_LOCK.encode()).hexdigest()
    assert fp["matches_lock"] is False and fp["lock_mismatches"]["version"][0]["name"] == "alpha"
    assert "uv sync --frozen --all-extras" in env.text(fp) and "alpha" in env.text(fp)
    monkeypatch.setattr(env, "installed", lambda: dict(good))
    assert env.fingerprint()["matches_lock"] is True


def test_no_lock_is_recorded_as_such(tmp_path, monkeypatch):
    monkeypatch.setenv("BENCHANALYST_LOCK", str(tmp_path / "missing.lock"))
    fp = env.fingerprint()
    assert fp["lock"] == {"sha256": None, "path": None, "note": "no lock"} and fp["matches_lock"] is None


def test_sync_commands_name_the_environment_and_never_drop_extras(tmp_path):
    proj = tmp_path / "proj"
    assert env.sync_command(env_dir=proj / ".venv", project=proj) == f"uv sync --frozen --all-extras --project {proj}"
    other = env.sync_command(extras=["leiden"], inexact=True, env_dir=tmp_path / "venv", project=proj)
    assert other == f"UV_PROJECT_ENVIRONMENT={tmp_path / 'venv'} uv sync --frozen --inexact --extra leiden --project {proj}"


# ------------------------------------------------------------------ the run's record and the lock store
def test_run_record_backends_and_the_lock_store(tmp_path):
    (tmp_path / "data").mkdir()
    ws = T.Workspace(tmp_path / "data", tmp_path / "run")
    assert ws.environment["lock"]["sha256"]                      # fingerprint taken when the run started
    model = tmp_path / "Immune_All_Low.pkl"
    model.write_bytes(b"not really a model")
    env.record_backend(ws, "scrna.clustering", "leiden (igraph)")
    env.record_backend(ArtifactStore(tmp_path / "run"), "celltypist.model",
                       {"model": "Immune_All_Low.pkl", "version": "v2", "source": "doi:x", "path": str(model)})
    codes = {f.code for f in ws.findings.items}
    assert {"env.scrna_clustering", "env.celltypist_model"} <= codes      # info findings name the backends
    assert all(f.severity == "info" for f in ws.findings.items if f.code.startswith("env."))
    (tmp_path / "run" / "recipe.json").write_text(json.dumps({"assays": {"scrna": {"ops": [{"op": "process"}]}}}))
    short = env.write_run_record(ws)
    rec = env.load(tmp_path / "run")
    assert short["lock_sha256"] == rec["lock"]["sha256"] and short["backends"]["scrna.clustering"] == "leiden"
    assert rec["backends_used"]["scrna.clustering"]["igraph"] == rec["installed"].get("igraph")
    m = rec["backends_used"]["celltypist.model:Immune_All_Low.pkl"]
    assert m["sha256"] == hashlib.sha256(b"not really a model").hexdigest() and m["version"] == "v2"
    assert {"scanpy", "anndata", "numba", "pynndescent", "igraph", "leidenalg", "celltypist", "numpy"} <= set(
        rec["tool_packages"])
    assert rec["rebuild"]["command"].startswith("UV_PROJECT_ENVIRONMENT=<dir> uv sync --frozen --all-extras --project ")
    assert rec["rebuild"]["lock_store"] is None
    # one copy of each distinct lock under <home>/environments/<sha>/, never one per run
    home = tmp_path / "home"
    d = env.store_lock(home, rec)
    assert d == home / "environments" / rec["lock"]["sha256"]
    assert hashlib.sha256((d / "uv.lock").read_bytes()).hexdigest() == rec["lock"]["sha256"]
    assert (d / "pyproject.toml").read_bytes() == (REAL_LOCK.parent / "pyproject.toml").read_bytes()
    rb = env.attach_home(tmp_path / "run", home)
    assert rb["lock_store"] == str(d) and rb["command"].endswith(f"--project {d}")
    assert env.load(tmp_path / "run")["rebuild"]["lock_store"] == str(d)
    env.store_lock(home, rec)
    assert len(list((home / "environments").iterdir())) == 1
    assert not (tmp_path / "run" / "uv.lock").exists()


def test_scripted_run_writes_environment_and_reproduce_passes(flow_dir, tmp_path):
    out = tmp_path / "run"
    meta = _flow_run(flow_dir, out)
    assert meta["finished"], meta
    rec = env.load(out)
    assert rec and rec["lock"]["sha256"] and rec["installed"]
    assert meta["environment"] == env.short(rec)
    assert {"flowio", "flowkit", "numpy", "scipy"} <= set(rec["tool_packages"])
    assert json.loads((out / "meta.json").read_text())["environment"]["installed_sha256"] == rec["installed_sha256"]
    rep = subprocess.run([sys.executable, str(out / "reproduce.py"), str(flow_dir.path), str(tmp_path / "rep")],
                         capture_output=True, text=True)
    assert rep.returncode == 0, rep.stderr
    assert "Environment: the same as when the analysis ran." in rep.stdout
    got = env.load(tmp_path / "rep")
    assert got["replay"]["level"] == "same" and got["replay"]["source_environment"] == env.short(rec)
    assert got["tool_packages"] == rec["tool_packages"]
    # the CLI: the fingerprint, and the check against the run (0 = nothing that changes results)
    assert cli.main(["env", "--check", str(out)]) == 0


# ------------------------------------------------------------------ methods text from the record
def _scrna_run(tmp_path, with_record=True, clustering="louvain"):
    run = tmp_path / ("rec" if with_record else "old")
    run.mkdir()
    (run / "recipe.json").write_text(json.dumps({"assays": {"scrna": {"ops": [
        {"op": "load", "files": ["pbmc.h5ad"]}, {"op": "process", "resolution": 0.8, "n_pcs": 20},
        {"op": "subcluster", "resolution": 0.5}]}}}))
    (run / "meta.json").write_text(json.dumps({"model": "qwen-test", "settings": {}}))
    if with_record:
        fp = copy.deepcopy(env.fingerprint())
        fp["installed"] = {**fp["installed"], "scanpy": "0.0.1", "numpy": "1.0.0"}
        fp["backends_used"] = {"scrna.clustering": {"value": clustering, "detail": clustering}}
        (run / "environment.json").write_text(json.dumps(fp))
    return run


def test_methods_text_reads_versions_from_the_record(tmp_path):
    md = methods_mod.methods_markdown(_scrna_run(tmp_path))
    assert "Software (versions recorded when the analysis ran)" in md
    assert "scanpy 0.0.1" in md and "numpy 1.0.0" in md                 # the record's, not the live environment's
    assert "uv.lock sha256" in md and "uv sync --frozen" in md
    assert "Louvain algorithm" in md and "Leiden algorithm" not in md and "Fast unfolding of communities" in md
    assert "(Louvain, resolution 0.5)" in md
    old = methods_mod.methods_markdown(_scrna_run(tmp_path, with_record=False))
    assert "versions at the time this text was written" in old and "Leiden algorithm" in old
    assert f"scanpy {methods_mod.version('scanpy')}" in old


# ------------------------------------------------------------------ comparing environments
def test_compare_levels_and_what_counts_as_result_affecting(monkeypatch, tmp_path):
    cur = copy.deepcopy(env.fingerprint())
    base = copy.deepcopy(cur)
    base["tool_packages"] = {"numpy": cur["installed"]["numpy"], "scipy": cur["installed"]["scipy"],
                             "cellpose": None}
    base["backends_used"] = {}
    assert env.compare(base, cur)["level"] == "same"
    # a package the tools used at another version: result-affecting
    r = copy.deepcopy(base)
    r["tool_packages"]["numpy"] = "0.0.1"
    chk = env.compare(r, cur)
    assert chk["level"] == "warn" and chk["items"][0]["what"] == "numpy" and "numpy was 0.0.1" in chk["message"]
    # another package (not one the tools used) and another commit: information only
    r = copy.deepcopy(base)
    r["installed"] = {**r["installed"], "tornado": "0.1"}
    r["installed_sha256"] = "0" * 64
    r["benchanalyst"] = {**r["benchanalyst"], "commit": "f" * 40}
    chk = env.compare(r, cur)
    assert chk["level"] == "info" and {i["kind"] for i in chk["items"]} == {"installed", "commit"}
    assert "tornado 0.1" in chk["items"][-1]["message"] or "tornado 0.1" in json.dumps(chk["items"])
    # Leiden used, missing now: refused with the install command (never a silent Louvain fallback)
    louvain_here = copy.deepcopy(cur)
    louvain_here["backends"]["scrna.clustering"] = {"value": "louvain", "detail": env.LOUVAIN_DETAIL}
    r = copy.deepcopy(base)
    r["backends_used"] = {"scrna.clustering": {"value": "leiden"}}
    chk = env.compare(r, louvain_here)
    assert chk["level"] == "refuse"
    assert "--inexact --extra leiden" in chk["items"][0]["install"] and "Install it with" in chk["message"]
    # Louvain used, Leiden here: another clustering backend, result-affecting
    r["backends_used"] = {"scrna.clustering": {"value": "louvain"}}
    leiden_here = copy.deepcopy(cur)
    leiden_here["backends"]["scrna.clustering"] = {"value": "leiden", "detail": env.LEIDEN_DETAIL}
    assert env.compare(r, leiden_here)["level"] == "warn"
    # Cellpose used and missing: refused
    r["backends_used"] = {"ihc.segmentation": {"value": "cellpose"}}
    nocp = copy.deepcopy(cur)
    nocp["backends"]["ihc.cellpose"] = {"available": False, "version": None}
    assert env.compare(r, nocp)["level"] == "refuse"
    # calcium cells found with Cellpose and cellpose missing: refused; another model file: result-affecting
    r["backends_used"] = {"calcium.segmentation": {"value": "cellpose", "model_name": "cpsam_v2", "sha256": "b" * 64}}
    chk = env.compare(r, nocp)
    assert chk["level"] == "refuse" and chk["items"][0]["what"] == "Cell (ROI) detection"
    assert "cellpose" in chk["items"][0]["install"]
    mdir = tmp_path / "cp-models"
    mdir.mkdir()
    (mdir / "cpsam_v2").write_bytes(b"other weights")
    monkeypatch.setenv("CELLPOSE_LOCAL_MODELS_PATH", str(mdir))
    cp_here = copy.deepcopy(cur)
    cp_here["backends"]["ihc.cellpose"] = {"available": True, "version": "4.2.1.1"}
    chk = env.compare(r, cp_here)
    assert chk["level"] == "warn" and chk["items"][0]["kind"] == "model"
    r["backends_used"]["calcium.segmentation"]["sha256"] = hashlib.sha256(b"other weights").hexdigest()
    assert env.compare(r, cp_here)["level"] == "same"
    # a CellTypist model missing, or another version of it: result-affecting
    r["backends_used"] = {"celltypist.model:M.pkl": {"model": "M.pkl", "version": "v2", "sha256": "a" * 64}}
    monkeypatch.setattr(env, "celltypist_models", lambda home=None: {})
    assert env.compare(r, cur)["items"][0]["kind"] == "model" and env.compare(r, cur)["level"] == "warn"
    monkeypatch.setattr(env, "celltypist_models", lambda home=None: {"M.pkl": {"version": "v3", "folder": "/nowhere"}})
    chk = env.compare(r, cur)
    assert chk["level"] == "warn" and chk["items"][0]["current"] == "v3"
    monkeypatch.setattr(env, "celltypist_models", lambda home=None: {"M.pkl": {"version": "v2", "folder": "/nowhere"}})
    assert env.compare(r, cur)["level"] == "same"
    # a run made before records existed: unknown, nothing blocks
    assert env.compare(None, cur)["level"] == "unknown"


def test_custom_steps_versions_are_checked_without_a_record(tmp_path):
    run = tmp_path / "old"
    run.mkdir()
    numpy_now = env.installed()["numpy"]
    (run / "recipe.json").write_text(json.dumps({"custom_steps": [
        {"name": "ocr_rates", "packages": {"python": "3.0.0", "numpy": numpy_now, "pandas": "0.0.1"}}]}))
    chk = env.replay_check(run)
    assert chk["level"] == "warn" and [i["what"] for i in chk["items"] if i["level"] == "warn"] == ["pandas"]
    assert "custom step ocr_rates" in chk["message"]
    wf = {"recipe": json.loads((run / "recipe.json").read_text())}          # a workflow saved before records existed
    with pytest.raises(env.EnvironmentChanged):
        env.guard_workflow(wf)
    assert env.guard_workflow(wf, allow=True)["confirmed"]


def test_guard_warns_needs_confirmation_and_refusal_cannot_be_overridden(tmp_path, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    rec = copy.deepcopy(env.fingerprint())
    rec["tool_packages"] = {"numpy": "0.0.1"}
    rec["backends_used"] = {}
    (run / "environment.json").write_text(json.dumps(rec))
    with pytest.raises(env.EnvironmentChanged) as e:
        env.guard(run)
    assert e.value.check["level"] == "warn"
    chk = env.guard(run, allow=True)                      # the scientist confirms: recorded in the run folder
    assert chk["confirmed"] and json.loads((run / env.CONFIRMED).read_text())[0]["differences"]
    assert env.guard(run)["confirmed"]                    # the same environment later: not asked again
    rec["backends_used"] = {"scrna.clustering": {"value": "leiden"}}
    (run / "environment.json").write_text(json.dumps(rec))
    monkeypatch.setattr(env, "_spec", lambda name: False if name == "igraph" else True)
    monkeypatch.setattr(env, "backends_present", lambda inst=None, home=None: {
        "scrna.clustering": env.clustering_here(inst)})
    with pytest.raises(env.EnvironmentChanged) as e:
        env.guard(run, allow=True)
    assert e.value.check["level"] == "refuse"


def test_reproduce_refuses_warns_and_allows(flow_dir, tmp_path):
    out = tmp_path / "run"
    assert _flow_run(flow_dir, out)["finished"]
    _tamper(out, lambda r: r["tool_packages"].update({"numpy": "0.0.1"}))
    cmd = [sys.executable, str(out / "reproduce.py"), str(flow_dir.path), str(tmp_path / "rep")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 3 and "numpy was 0.0.1" in r.stdout and "--allow-env-change" in r.stdout
    assert not (tmp_path / "rep" / "artifacts.json").exists()
    r = subprocess.run(cmd + ["--allow-env-change"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = env.load(tmp_path / "rep")["replay"]
    assert got["level"] == "warn" and got["confirmed"] and got["differences"][0]["recorded"] == "0.0.1"
    assert cli.main(["env", "--check", str(out)]) == 3
    # a backend it used that is missing here: refused even with the flag, with what to install
    _tamper(out, lambda r: r.update(backends_used={"ihc.segmentation": {"value": "stardist"}}))
    r = subprocess.run(cmd + ["--allow-env-change"], capture_output=True, text=True)
    if not env.backends_present()["ihc.stardist"]["available"]:
        assert r.returncode == 4 and "stardist is not installed here" in r.stdout


def test_regate_checks_the_environment_and_records_both(flow_dir, tmp_path):
    src = tmp_path / "run"
    assert _flow_run(flow_dir, src)["finished"]
    changes = [{"gate": "T", "channel": "CD3", "threshold": 500.0}]
    meta = rev.regate(src, tmp_path / "v2", changes)              # same environment: no question asked
    assert meta["finished"] and env.load(tmp_path / "v2")["replay"]["level"] == "same"
    assert "Environment: the original ran with uv.lock" in (tmp_path / "v2" / "report.md").read_text()
    _tamper(src, lambda r: r["tool_packages"].update({"scipy": "0.0.1"}))
    with pytest.raises(env.EnvironmentChanged):
        rev.regate(src, tmp_path / "v3", changes)
    meta = rev.regate(src, tmp_path / "v4", changes, allow_env_change=True)
    assert meta["finished"] and meta["environment"]["lock_sha256"]
    rep = (tmp_path / "v4" / "report.md").read_text()
    assert "confirmed by the scientist" in rep and "scipy was 0.0.1" in rep
    rp = env.load(tmp_path / "v4")["replay"]
    assert rp["confirmed"] and rp["source_environment"]["installed_sha256"] and rp["differences"]


def test_web_replay_warning_confirmation_and_routes(flow_dir, tmp_path):
    client = ScriptedClient(_gating(review=False))
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=20), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "flow"}).json()["id"]
    assert _wait(c, jid)["status"] == "finished"
    rec = env.load(home / "runs" / jid)
    assert (home / "environments" / rec["lock"]["sha256"] / "uv.lock").is_file()      # the lock store
    assert rec["rebuild"]["lock_store"] == str(home / "environments" / rec["lock"]["sha256"])
    st = c.get("/api/environment").json()
    assert st["lock"]["sha256"] == rec["lock"]["sha256"] and "uv sync --frozen --all-extras" in st["sync_command"]
    assert st["stored_locks"] == [rec["lock"]["sha256"]] and "scrna.clustering" in st["backends"]
    re_ = c.get(f"/api/runs/{jid}/environment").json()
    assert re_["recorded"] and re_["check"]["level"] == "same" and re_["rebuild"]["command"]
    _tamper(home / "runs" / jid, lambda r: r["tool_packages"].update({"numpy": "0.0.1"}))
    changes = [{"gate": "T", "channel": "CD3", "threshold": 500.0}]
    r = c.post(f"/api/runs/{jid}/regate", json={"changes": changes})
    assert r.status_code == 409 and r.json()["can_confirm"] and r.json()["environment"]["level"] == "warn"
    assert "numpy was 0.0.1" in r.json()["detail"]
    r = c.post(f"/api/runs/{jid}/adjust", json={"responses": [{"kind": "gates", "changes": changes}]})
    assert r.status_code == 409
    r = c.post(f"/api/runs/{jid}/regate", json={"changes": changes, "allow_env_change": True})
    assert r.status_code == 200, r.text
    assert _wait(c, r.json()["id"])["status"] == "finished"
    assert env.load(home / "runs" / r.json()["id"])["replay"]["confirmed"]
    assert c.get(f"/api/runs/{jid}/environment").json()["confirmed"]       # kept: not asked again here
    assert c.post(f"/api/runs/{jid}/environment/confirm").status_code == 200


# ------------------------------------------------------------------ pinned backends in new runs
def _no_leiden(monkeypatch):
    real = env.backends_present

    def fake(inst=None, home=None):
        got = real(inst, home)
        got["scrna.clustering"] = {"value": "louvain", "detail": env.LOUVAIN_DETAIL}
        return got
    monkeypatch.setattr(env, "backends_present", fake)


def test_pinned_backend_missing_stops_a_batch_run(flow_dir, tmp_path, monkeypatch):
    _no_leiden(monkeypatch)
    meta = _flow_run(flow_dir, tmp_path / "run", settings={"scrna.clustering": "leiden"})
    assert not meta["finished"] and meta["turns"] == 0
    assert "pinned backend missing" in meta["reason"] and "--extra leiden" in meta["reason"]
    if not env.backends_present()["ihc.cellpose"]["available"]:
        meta = _flow_run(flow_dir, tmp_path / "run2", settings={"ihc.segment_method": "cellpose"})
        assert "Nucleus segmentation with cellpose is pinned" in meta["reason"]
    assert _flow_run(flow_dir, tmp_path / "run3", settings={"ihc.segment_method": "skimage"})["finished"]


def test_pinned_backend_missing_asks_in_an_interactive_run(flow_dir, tmp_path, monkeypatch):
    _no_leiden(monkeypatch)
    asked = []
    meta = _flow_run(flow_dir, tmp_path / "stop", settings={"scrna.clustering": "leiden"}, interactive=True,
                     ask=lambda q, o: (asked.append((q, o)), env.STOP_ANSWER)[1])
    assert not meta["finished"] and "Leiden clustering is pinned" in asked[0][0] and len(asked[0][1]) == 2
    meta = _flow_run(flow_dir, tmp_path / "go", settings={"scrna.clustering": "leiden"}, interactive=True,
                     ask=lambda q, o: o[1])
    assert meta["finished"] and "scrna.clustering" not in meta["settings"]
    rec = env.load(tmp_path / "go")
    assert rec["backends_used"]["scrna.clustering.override"]["pinned"] == "leiden"


def test_pins_and_problems():
    assert env.pinned_backends({"scrna.clustering": "leiden", "ihc.segment_method": "skimage"}) == {
        "scrna.clustering": "leiden"}
    here = {"backends": {"scrna.clustering": {"value": "leiden"}, "ihc.cellpose": {"available": False}}}
    assert env.pin_problems({"scrna.clustering": "leiden"}, here) == []
    assert env.pin_problems({"scrna.clustering": "louvain"}, here)[0]["install"] is None
    assert env.pin_problems({"ihc.segmentation": "cellpose"}, here)[0]["fallback"].startswith("skimage")


# ------------------------------------------------------------------ workflows and their packages
def test_workflow_records_environment_manifest_and_import_preview(flow_dir, tmp_path, monkeypatch):
    run = tmp_path / "run"
    assert _flow_run(flow_dir, run)["finished"]
    _tamper(run, lambda r: r.update(backends_used={"scrna.clustering": {"value": "leiden"}}))
    wfs = wf_mod.Workflows(tmp_path / "home")
    wf = wfs.save_from_run(run, "Blood T cells")
    assert wf["environment"]["lock_sha256"] == env.load(run)["lock"]["sha256"]
    assert wf["backends"] == {"scrna.clustering": "leiden"}
    assert wf_mod.guided(wf)[0]["scrna.clustering"] == "leiden"           # the pin arrives as its setting
    assert "path" not in json.dumps(wf["environment"]["benchanalyst"])
    data, rep = pkg.build_package(wf)
    m = rep["manifest"]["environment"]
    assert m["lock_sha256"] == wf["environment"]["lock_sha256"] and m["required_extras"] == ["leiden"]
    assert m["backends"] == {"scrna.clustering": {"value": "leiden"}} and m["pins"] == {"scrna.clustering": "leiden"}
    assert m["packages"]["flowio"] == env.installed()["flowio"]
    assert "environment" not in json.loads(zipfile.ZipFile(__import__("io").BytesIO(data)).read("workflow.json"))
    res = pkg.inspect_package(data, "wf.bawf")
    assert not res["refusals"], res["refusals"]
    pv = pkg.preview(res)["environment"]
    assert pv["same_lock"] and pv["extras"][0]["name"] == "leiden" and pv["different_packages"] == []
    # missing here: the preview and the notes say so, with the install command
    _no_leiden(monkeypatch)
    monkeypatch.setattr(env, "fingerprint", (lambda real: lambda **k: {**real(**k), "extras": {"leiden": False}})(
        env.fingerprint))
    pv = pkg.preview(pkg.inspect_package(data, "wf.bawf"))["environment"]
    assert set(pv["missing"]) == {"leiden", "scrna.clustering"} and "--inexact --extra leiden" in pv["install"]
    assert any("does not have" in n for n in pkg.inspect_package(data, "wf.bawf")["notes"])
    imported = pkg.import_package(wfs, data, file_name="wf.bawf")
    assert imported["environment"]["lock_sha256"] == m["lock_sha256"] and imported["backends"] == wf["backends"]
    # an environment field of the wrong shape is refused (untrusted data)
    buf = __import__("io").BytesIO()
    with zipfile.ZipFile(__import__("io").BytesIO(data)) as z, zipfile.ZipFile(buf, "w") as out:
        for n in z.namelist():
            b = z.read(n)
            if n == "manifest.json":
                mm = json.loads(b)
                mm["environment"]["lock_sha256"] = "not a sha; rm -rf /"
                b = json.dumps(mm).encode()
            out.writestr(n, b)
    assert any("environment.lock_sha256" in r for r in pkg.inspect_package(buf.getvalue(), "x.bawf")["refusals"])


def test_workflow_replay_checks_the_environment(flow_dir, tmp_path):
    run = tmp_path / "run"
    assert _flow_run(flow_dir, run)["finished"]
    wf = wf_mod.Workflows(tmp_path / "home").save_from_run(run, "Blood T cells")
    meta = wf_mod.replay_flow(wf, flow_dir.path, tmp_path / "r1")
    assert meta["finished"] and env.load(tmp_path / "r1")["replay"]["level"] == "same"
    wf["environment"]["packages"]["numpy"] = "0.0.1"
    with pytest.raises(env.EnvironmentChanged):
        wf_mod.replay_flow(wf, flow_dir.path, tmp_path / "r2")
    meta = wf_mod.replay_flow(wf, flow_dir.path, tmp_path / "r3", allow_env_change=True)
    assert meta["finished"] and env.load(tmp_path / "r3")["replay"]["confirmed"]


# ------------------------------------------------------------------ the CLI
def test_cli_env_prints_the_fingerprint(capsys, tmp_path):
    assert cli.main(["env"]) == 0
    out = capsys.readouterr().out
    assert "uv.lock" in out and "Installed" in out and "Clustering" in out
    assert cli.main(["env", "--json"]) == 0
    fp = json.loads(capsys.readouterr().out)
    assert fp["installed_sha256"] == env.fingerprint()["installed_sha256"]
    (tmp_path / "old").mkdir()
    assert cli.main(["env", "--check", str(tmp_path / "old")]) == 0       # no record: said, not refused
    assert "before BioAnalyst recorded its environment" in capsys.readouterr().out


def test_settings_layout_places_the_clustering_pin():
    from benchanalyst import settings as sett
    from benchanalyst.settings_layout import layout
    assert sett.coerce("scrna.clustering", "leiden") == "leiden"
    with pytest.raises(sett.SettingError):
        sett.coerce("scrna.clustering", "kmeans")
    assert layout()["rows"]["scrna.clustering"]["advanced"] is True


def test_an_installed_copy_reports_its_build_stamp(tmp_path):
    """Outside git (the desktop installer's copy), the commit comes from BUILD_COMMIT.json beside the package."""
    from benchanalyst import environment as E
    pkg = tmp_path / "benchanalyst"
    pkg.mkdir()
    assert E.git_commit(pkg) == (None, None)
    (tmp_path / "BUILD_COMMIT.json").write_text('{"commit": "' + "a" * 40 + '", "ref": "refs/tags/v9", "dirty": false}')
    assert E.git_commit(pkg) == ("a" * 40, "refs/tags/v9")
    assert E.build_stamp(pkg)["dirty"] is False
    (tmp_path / "BUILD_COMMIT.json").write_text("not json")
    assert E.git_commit(pkg) == (None, None)
