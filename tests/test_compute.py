"""Heavy steps on the lab's cluster (compute.py), against fake sbatch / squeue / sacct / scancel scripts on PATH that
run the batch script in the background and keep each job's state in files, as Slurm's controller would."""

import json
import os
import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools)
import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
from benchanalyst import compute, environment, explog, methods
from benchanalyst import settings as sett
from benchanalyst import settings_layout
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.scrna import ScrnaError, ScrnaSession
from benchanalyst.synth_scrna import make_dataset

HERE = Path(__file__).resolve().parent

SBATCH = r"""#!/bin/bash
D="$FAKE_SLURM_DIR"
echo "$*" >> "$D/sbatch.calls"
if [ -n "$FAKE_SBATCH_FAIL" ]; then echo "sbatch: error: invalid partition specified: $FAKE_SBATCH_FAIL" >&2; exit 1; fi
script="${@: -1}"
n=$(( $(cat "$D/next" 2>/dev/null || echo 100) + 1 )); echo $n > "$D/next"
cp "$script" "$D/$n.sh"; pwd > "$D/$n.cwd"
log=$(sed -n 's/^#SBATCH --output=//p' "$script" | head -1); log=${log:-slurm-$n.out}
echo PENDING > "$D/$n.state"
(
  sleep "${FAKE_SLURM_PENDING_S:-0.6}"
  [ -f "$D/$n.cancelled" ] && exit 0
  echo RUNNING > "$D/$n.state"
  SLURM_JOB_ID=$n bash "$script" > "$log" 2>&1
  rc=$?
  if [ -f "$D/$n.cancelled" ]; then s=CANCELLED; elif [ $rc -eq 0 ]; then s=COMPLETED; else s=FAILED; fi
  echo "$rc" > "$D/$n.rc"; echo "$s" > "$D/$n.state"
) </dev/null >/dev/null 2>&1 &
echo $! > "$D/$n.pid"
echo "$n;fakecluster"
"""
SQUEUE = r"""#!/bin/bash
D="$FAKE_SLURM_DIR"
while [ $# -gt 0 ]; do case "$1" in -j) id="$2"; shift;; esac; shift; done
s=$(cat "$D/$id.state" 2>/dev/null) || { echo "slurm_load_jobs error: Invalid job id specified" >&2; exit 1; }
case "$s" in PENDING) echo "PENDING||Priority";; RUNNING) echo "RUNNING|fakenode1|None";; esac
exit 0
"""
SACCT = r"""#!/bin/bash
D="$FAKE_SLURM_DIR"
if [ -n "$FAKE_NO_SACCT" ]; then echo "sacct: error: Slurm accounting storage is disabled" >&2; exit 1; fi
while [ $# -gt 0 ]; do case "$1" in -j) id="$2"; shift;; esac; shift; done
s=$(cat "$D/$id.state" 2>/dev/null) || exit 0
case "$s" in PENDING|RUNNING) ;; *) [ -n "$FAKE_SACCT_STATE" ] && s="$FAKE_SACCT_STATE";; esac
rc=$(cat "$D/$id.rc" 2>/dev/null || echo 0)
echo "$id|$s|$rc:0|fakenode1|2026-12-31T10:00:00|2026-12-31T10:00:01|2026-12-31T10:00:05|00:00:04|fakepart"
"""
SCANCEL = r"""#!/bin/bash
D="$FAKE_SLURM_DIR"; id="$1"
echo "$id" >> "$D/scancel.calls"
touch "$D/$id.cancelled"
pid=$(cat "$D/$id.pid" 2>/dev/null) && { pkill -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null; }
echo CANCELLED > "$D/$id.state"
"""

ON = {"compute.slurm": True, "compute.partition": "fakepart"}


@pytest.fixture
def slurm(tmp_path, monkeypatch):
    """Fake Slurm commands first on PATH; their state in tmp_path/slurm. Polls are fast."""
    bin_, state = tmp_path / "bin", tmp_path / "slurm"
    bin_.mkdir()
    state.mkdir()
    for name, text in (("sbatch", SBATCH), ("squeue", SQUEUE), ("sacct", SACCT), ("scancel", SCANCEL)):
        p = bin_ / name
        p.write_text(text)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SLURM_DIR", str(state))
    # the job imports this module's functions by name
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(HERE), os.environ.get("PYTHONPATH", "")]))
    monkeypatch.setattr(compute, "POLL_FIRST", 0.2)
    monkeypatch.setattr(compute, "POLL_MAX", 0.5)
    monkeypatch.setattr(compute, "RESULT_GRACE", 5.0)
    monkeypatch.setattr(compute, "UNKNOWN_GRACE", 5.0)
    return state


def _calls(state, name):
    p = state / f"{name}.calls"
    return p.read_text().split("\n")[:-1] if p.exists() else []


def _ws(out, settings, stop=None):
    notes, log = [], []
    ws = SimpleNamespace(out_dir=Path(out), settings=settings, stop_requested=stop,
                         live=lambda kind, **f: notes.append((kind, f)),
                         event_log=lambda kind, **f: log.append((kind, f)))
    Path(out).mkdir(parents=True, exist_ok=True)
    return ws, notes, log


# functions the jobs run (module-level, so the job imports them by name)
def add(a, b, scale=1):
    return {"sum": (a + b) * scale, "host": os.uname().nodename, "array": np.arange(5) * scale}


def boom():
    print("loading the data for boom")
    raise RuntimeError("boom on the node")


def assay_error():
    raise ScrnaError("highly variable gene selection failed (test); try fewer n_hvg or no batch_key")


def killed():
    print("allocating 900 GB", flush=True)
    os._exit(137)


def slow():
    time.sleep(120)
    return "never"


# ------------------------------------------------------------------ the offload itself
def test_submit_runs_the_job_and_returns_its_result(slurm, tmp_path):
    ws, notes, log = _ws(tmp_path / "run", {**ON, "compute.gpus": 1, "compute.account": "lab42"})
    out = compute.run(add, 2, 3, scale=10, label="add numbers", ws=ws)
    assert out["sum"] == 50 and list(out["array"]) == [0, 10, 20, 30, 40]
    # one job, from its folder inside the run, with the lab's resources in #SBATCH lines
    (job,) = [x for x in (slurm / "next").read_text().split()]
    script = (slurm / f"{job}.sh").read_text()
    for line in ("#SBATCH --job-name=ba-add-numbers", "#SBATCH --output=job.log", "#SBATCH --partition=fakepart",
                 "#SBATCH --account=lab42", "#SBATCH --time=02:00:00", "#SBATCH --mem=64G",
                 "#SBATCH --cpus-per-task=8", "#SBATCH --gres=gpu:1"):
        assert line in script.splitlines(), line
    assert f"exec {sys.executable} -m benchanalyst.compute" in script
    folder = tmp_path / "run" / ".compute" / "1-add-numbers"
    assert Path((slurm / f"{job}.cwd").read_text().strip()) == folder
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700 and stat.S_IMODE(folder.parent.stat().st_mode) == 0o700
    assert (folder / "job.sh").exists() and (folder / "job.log").exists()
    assert not (folder / "call.pkl").exists() and not (folder / "result.pkl").exists()   # the pickles are scratch
    # where it ran, for the methods and environment.json
    (step,) = compute.load_record(tmp_path / "run")
    assert step["job_id"] == job and step["state"] == "COMPLETED" and step["node"] == "fakenode1" and step["ok"]
    assert step["partition"] == "fakepart" and step["elapsed"] == "00:00:04" and step["resources"]["gpus"] == 1
    assert step["worker"]["job_id"] == job and step["worker"]["same_python"] is True
    assert step["function"] == "test_compute.add"
    # the scientist saw it queue, run and come back
    texts = [f["text"] for k, f in notes if k == "note"]
    assert any(f"Slurm job {job}, PENDING" in t for t in texts), texts
    assert any(f"running on node fakenode1 (Slurm job {job})" in t for t in texts), texts
    assert any("back from the cluster" in t for t in texts), texts
    assert [f["state"] for k, f in log if k == "compute"] == ["SUBMITTED", "RUNNING", "COMPLETED"]
    line = explog._line({"kind": "compute", **log[-1][1]})
    assert f"Slurm job {job} completed on fakenode1" in line
    # the next step gets the next folder
    compute.run(add, 1, 1, label="add numbers", ws=ws)
    assert (tmp_path / "run" / ".compute" / "2-add-numbers").is_dir() and len(compute.load_record(ws.out_dir)) == 2


def test_failed_job_is_a_clear_error_with_the_log(slurm, tmp_path):
    ws, notes, _ = _ws(tmp_path / "run", ON)
    with pytest.raises(compute.ComputeError) as e:
        compute.run(boom, label="boom", ws=ws)
    msg = str(e.value)
    assert "boom failed on the cluster, in Slurm job" in msg and "RuntimeError: boom on the node" in msg
    assert "Last lines of the job's log" in msg and "loading the data for boom" in msg and "Traceback" in msg
    (step,) = compute.load_record(ws.out_dir)
    assert not step["ok"] and step["state"] == "FAILED" and "boom on the node" in step["error"]
    # the assay's own error comes back as itself, as when the step runs here
    with pytest.raises(ScrnaError, match="highly variable gene selection failed"):
        compute.run(assay_error, label="hvg", ws=ws)


def test_out_of_memory_and_refused_jobs_say_what_to_change(slurm, tmp_path, monkeypatch):
    ws, _, _ = _ws(tmp_path / "run", ON)
    monkeypatch.setenv("FAKE_SACCT_STATE", "OUT_OF_MEMORY")
    with pytest.raises(compute.ComputeError) as e:
        compute.run(killed, label="big", ws=ws)
    assert "ended OUT_OF_MEMORY" in str(e.value) and "more memory" in str(e.value)
    assert "allocating 900 GB" in str(e.value)
    monkeypatch.delenv("FAKE_SACCT_STATE")
    monkeypatch.setenv("FAKE_SBATCH_FAIL", "nope")
    with pytest.raises(compute.ComputeError, match="Slurm refused the job.*invalid partition"):
        compute.run(add, 1, 2, label="refused", ws=ws)


def test_without_accounting_the_result_file_is_enough(slurm, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_NO_SACCT", "1")
    ws, _, _ = _ws(tmp_path / "run", ON)
    assert compute.run(add, 4, 5, label="no sacct", ws=ws)["sum"] == 9
    (step,) = compute.load_record(ws.out_dir)
    assert step["state"] == "COMPLETED" and step["node"] == "fakenode1" and step["started"] and step["ended"]


def test_stopping_the_analysis_cancels_the_job(slurm, tmp_path):
    seen = {}

    def stop():                 # the scientist presses Stop once the job runs
        st = (slurm / "101.state").read_text().strip() if (slurm / "101.state").exists() else None
        if st == "RUNNING":
            seen.setdefault("t", time.monotonic())
        return "t" in seen and time.monotonic() - seen["t"] > 1.0

    ws, notes, log = _ws(tmp_path / "run", ON, stop=stop)
    t0 = time.monotonic()
    with pytest.raises(compute.ComputeError, match="stopped.*Slurm job 101 was cancelled"):
        compute.run(slow, label="slow", ws=ws)
    assert time.monotonic() - t0 < 30
    assert "101" in _calls(slurm, "scancel")
    pid = int((slurm / "101.pid").read_text())
    time.sleep(0.5)
    assert not Path(f"/proc/{pid}").exists() or "zombie" in Path(f"/proc/{pid}/status").read_text().lower()
    (step,) = compute.load_record(ws.out_dir)
    assert step["state"] == "CANCELLED" and not step["ok"]
    assert ("compute", {"step": "slow", "job": "101", "state": "CANCELLED", "reason": "analysis stopped"}) in log


def test_only_module_level_functions_go(slurm, tmp_path):
    ws, _, _ = _ws(tmp_path / "run", ON)
    with pytest.raises(compute.ComputeError, match="module-level"):
        compute.run(lambda: 1, label="lambda", ws=ws)
    assert _calls(slurm, "sbatch") == []


# ------------------------------------------------------------------ scRNA-seq: the same numbers on the cluster
@pytest.fixture(scope="module")
def scrna_data(tmp_path_factory):
    root = tmp_path_factory.mktemp("scrna")
    info = make_dataset(root / "d", seed=0)
    return root / "d", info


def _filtered(data, info, out):
    s = ScrnaSession(ArtifactStore(out))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    q = s.qc_summary(doublets=False, plot=False)
    s.filter(**{k: v for k, v in q["suggested_thresholds"].items() if v is not None})
    return s


def _process(data, info, out, settings):
    ws = T.Workspace(data, out)
    ws.settings = settings
    ws.assays["scrna"] = _filtered(data, info, out)
    text, err = T.execute(ws, "scrna_process", {"n_hvg": 500, "n_pcs": 20, "resolution": 0.5, "batch_key": "sample",
                                                "umap": True})
    assert not err, text
    return ws, json.loads(text)


def test_offloaded_scrna_processing_gives_exactly_the_local_numbers(slurm, scrna_data, tmp_path):
    data, info = scrna_data
    ws_here, here = _process(data, info, tmp_path / "here", {})
    assert _calls(slurm, "sbatch") == [] and not (tmp_path / "here" / ".compute").exists()
    # the lab's threshold above the data's size: still processed here
    _process(data, info, tmp_path / "small", {**ON, "compute.scrna_min_cells": 10_000_000})
    assert _calls(slurm, "sbatch") == []
    ws_there, there = _process(data, info, tmp_path / "there", {**ON, "compute.scrna_min_cells": 10})
    assert len(_calls(slurm, "sbatch")) == 1
    assert there.pop("computed_on").startswith("Slurm job 101 on node fakenode1")
    assert there == here
    a, b = ws_here.assays["scrna"].proc, ws_there.assays["scrna"].proc
    assert (a.obs["leiden"].astype(str).values == b.obs["leiden"].astype(str).values).all()
    for k in ("X_pca", "X_umap"):
        assert np.array_equal(a.obsm[k], b.obsm[k]), k
    assert np.array_equal(a.obsp["connectivities"].toarray(), b.obsp["connectivities"].toarray())
    assert np.array_equal(a.X.toarray() if hasattr(a.X, "toarray") else a.X,
                          b.X.toarray() if hasattr(b.X, "toarray") else b.X)
    assert list(a.var["highly_variable"]) == list(b.var["highly_variable"])
    # stored numbers are the same, and the recipe does not depend on where it ran
    num = lambda ws: {k: v.value for k, v in ws.store.items.items() if v.kind == "number"}  # noqa: E731
    assert num(ws_here) == num(ws_there)
    assert ws_here.assays["scrna"].recipe() == ws_there.assays["scrna"].recipe()
    # where it ran: environment.json and the methods text, only for the offloaded run
    ws_there.save_state()
    ws_here.save_state()
    environment.write_run_record(ws_there)
    environment.write_run_record(ws_here)
    env_there = json.loads((tmp_path / "there" / "environment.json").read_text())
    env_here = json.loads((tmp_path / "here" / "environment.json").read_text())
    assert env_there["compute"]["steps"][0]["node"] == "fakenode1" and "compute" not in env_here
    assert env_there["backends_used"]["scrna.clustering"]["compute"].startswith("Slurm job 101")
    value = lambda env: env["backends_used"]["scrna.clustering"]["value"]  # noqa: E731
    assert value(env_there) == value(env_here) == "leiden"
    m_there, m_here = methods.methods_markdown(tmp_path / "there"), methods.methods_markdown(tmp_path / "here")
    assert ("The scRNA-seq processing step ran as Slurm batch job 101 on the laboratory's computing cluster "
            "(node fakenode1; partition fakepart)") in m_there
    assert "Slurm" not in m_here


def test_slurm_off_or_missing_computes_here(tmp_path, monkeypatch):
    ws, notes, _ = _ws(tmp_path / "run", {})
    assert compute.offloader(ws) is None and not compute.slurm_available({})
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))          # on in Settings, but no sbatch here
    ws, notes, _ = _ws(tmp_path / "run2", ON)
    assert not compute.slurm_available(ON)
    assert compute.offloader(ws) is None and compute.offloader(ws) is None
    assert len(notes) == 1 and "not available where this analysis runs" in notes[0][1]["text"]


# ------------------------------------------------------------------ segmentation: Cellpose on the cluster
FAKE_CELLPOSE = '''
import numpy as np
from scipy import ndimage as ndi


class CellposeModel:
    """Stands in for cellpose's model, in its own package so the job on the node imports it too."""

    def __init__(self, gpu=False, **kw):
        self.gpu = gpu

    def eval(self, x, diameter=None, channels=None, channel_axis=None, **kw):
        x = np.asarray(x, float)
        if channel_axis is not None:
            x = np.take(x, 0, axis=channel_axis)
        lab, _ = ndi.label(ndi.gaussian_filter(x, 1.0) > x.mean() + 0.5 * x.std())
        return lab, None, None
'''


@pytest.fixture
def fake_cellpose(tmp_path, monkeypatch):
    pkg = tmp_path / "pkgs" / "cellpose"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "models.py").write_text(FAKE_CELLPOSE)
    monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(tmp_path / "pkgs"), os.environ.get("PYTHONPATH", "")]))
    yield
    for k in [k for k in sys.modules if k == "cellpose" or k.startswith("cellpose.")]:
        del sys.modules[k]


def test_cellpose_segmentation_on_the_cluster_matches_here(slurm, fake_cellpose, tmp_path):
    from benchanalyst.synth_ihc import make_images
    d = tmp_path / "ihc"
    make_images(d, seed=11, n_images=2, size=256)
    out = {}
    for where, settings in (("here", {}), ("there", {**ON, "compute.gpus": 1})):
        ws = T.Workspace(d, tmp_path / where)
        ws.settings = settings
        text, err = T.execute(ws, "ihc_load", {"pixel_size_um": 0.5})
        assert not err, text
        text, err = T.execute(ws, "ihc_segment", {"method": "cellpose", "nucleus_diameter_um": 7.5})
        assert not err, text
        out[where] = (ws, json.loads(text))
    (ws_h, r_h), (ws_t, r_t) = out["here"], out["there"]
    assert len(_calls(slurm, "sbatch")) == 1                                 # all images in one job
    s_h, s_t = ws_h.assays["ihc"], ws_t.assays["ihc"]
    for n in s_h.images:
        lh, lt = s_h.seg[n]["labels"], s_t.seg[n]["labels"]
        assert np.array_equal(lh, lt) and lh.max() > 0
    assert r_h == r_t
    bu_h = environment._RUNS[str((tmp_path / "here").resolve())]["ihc.segmentation"]
    bu_t = environment._RUNS[str((tmp_path / "there").resolve())]["ihc.segmentation"]
    assert bu_h["gpu"] is False and "compute" not in bu_h                   # here: as it always was recorded
    assert bu_t["gpu"] is True and bu_t["compute"].startswith("Slurm job 101 on node fakenode1")
    (step,) = compute.load_record(tmp_path / "there")
    assert step["step"] == "ihc-cellpose" and step["title"] == "Cellpose on 2 images"


def test_calcium_cellpose_on_the_cluster_matches_here(slurm, fake_cellpose, tmp_path, monkeypatch):
    from benchanalyst.assays import calcium as ca
    from benchanalyst.synth_calcium import make_movie, write_movie
    monkeypatch.setattr(ca, "_CELLPOSE", {})
    mv, _ = make_movie(shape=(200, 64, 64), fps=10, n_cells=6, seed=5)
    write_movie(tmp_path / "d", "fov1", mv, 10.0, 1.0)
    out = {}
    for where, settings in (("here", {}), ("there", ON)):
        ws = T.Workspace(tmp_path / "d", tmp_path / where)
        ws.settings = settings
        for name, args in (("calcium_load", {}),
                           ("calcium_detect_rois", {"method": "cellpose", "cell_diameter_um": 10})):
            text, err = T.execute(ws, name, args)
            assert not err, text
        out[where] = (ws, json.loads(text))
    (ws_h, r_h), (ws_t, r_t) = out["here"], out["there"]
    assert len(_calls(slurm, "sbatch")) == 1 and r_h == r_t and r_h["movies"][0]["rois"] > 0
    assert np.array_equal(ws_h.assays["calcium"].movies["fov1"].labels, ws_t.assays["calcium"].movies["fov1"].labels)
    bu_t = environment._RUNS[str((tmp_path / "there").resolve())]["calcium.segmentation"]
    assert bu_t["compute"].startswith("Slurm job 101 on node fakenode1") and bu_t["model_name"] == "cpsam_v2"
    assert "compute" not in environment._RUNS[str((tmp_path / "here").resolve())]["calcium.segmentation"]
    assert ws_t.assays["calcium"]._offload is None                  # the cluster is not kept with the session


# ------------------------------------------------------------------ the settings
def test_cluster_settings_are_checked_and_placed():
    assert sett.coerce("compute.time_limit", "1-12:00:00") == "1-12:00:00"
    assert sett.coerce("compute.memory", "500m") == "500M"
    for key, bad in (("compute.time_limit", "2 hours"), ("compute.memory", "64 GB"),
                     ("compute.partition", "gpu\n#SBATCH --x"), ("compute.account", "a b")):
        with pytest.raises(sett.SettingError):
            sett.coerce(key, bad)
    with pytest.raises(sett.SettingError):
        sett.coerce("compute.gpus", -1)
    rows = settings_layout.layout()["rows"]
    keys = [k for k in rows if k.startswith("compute.")]
    assert len(keys) == 8 and all(rows[k]["group"] == "Cluster (Slurm)" and rows[k]["category"] == "analysis"
                                  for k in keys)
    assert not rows["compute.slurm"]["advanced"] and rows["compute.memory"]["advanced"]
    assert sett.BY_KEY["compute.slurm"].default is False and compute.setting({}, "compute.scrna_min_cells") == 150000
    assert compute.resources_from({"compute.memory": "8G"}, {"gpus": 2}) == {
        "partition": None, "account": None, "time": "02:00:00", "mem": "8G", "cpus": 8, "gpus": 2}
