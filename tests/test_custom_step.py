"""Custom analysis steps (custom_step.py, custom_runner.py, tools_custom.py): the sandbox refuses each blocked
operation in each layer on its own (static check, audit hook, macOS kernel sandbox), results become artifacts with
provenance, the report tags and lists them, the setting gates the tool, the review checkpoint (accept, revise,
reject), replay reproduces the numbers, and a workflow keeps the code and needs approval to replay it."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from benchanalyst import agent
from benchanalyst import custom_step as cs
from benchanalyst import report as report_mod
from benchanalyst import tools as T
from benchanalyst import workflows as wf_mod
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.synth_seahorse import FILE, make_mito_stress
from benchanalyst.web import create_app
from conftest import ScriptedClient
from custom_scripts import MITO_CODE, MITO_CODE_NO_QC, PURPOSE, mito_steps

PROJECT = Path(__file__).resolve().parents[1]
SBX = cs.sandbox_exec_status()["available"]
needs_sbx = pytest.mark.skipif(not SBX, reason="sandbox-exec is not available here (the kernel layer is macOS only)")
HOOK_ONLY = {"use_lint": False, "use_sandbox_exec": False}           # the audit hook on its own
KERNEL_ONLY = {"use_lint": False, "use_hook": False, "use_sandbox_exec": True}   # sandbox-exec on its own


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    """A temporary HOME with a dummy ~/.ssh file (the real one is never read): the hook refuses reads outside its
    roots and the kernel profile denies reads under HOME, so both are tested on this stand-in."""
    cs._mpl_fontlists()                      # matplotlib's cache folder is looked up under the real HOME, once
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_dummy").write_text("dummy file, not a key\n")
    monkeypatch.setenv("HOME", str(home))
    return home / ".ssh" / "id_dummy"


@pytest.fixture
def csvdir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "data.csv").write_text("well,group,ocr\nA01,ctrl,10\nA02,ctrl,12\nB01,ko,7\n")
    return d


def _run(tmp_path, csvdir, code, name="out", **kw):
    kw.setdefault("timeout_s", 20)
    return cs.run_in_sandbox(code, {"data.csv": csvdir / "data.csv"}, tmp_path / name, **kw)


def _listener():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(0.3)
    return srv, srv.getsockname()[1]


def _no_connection(srv):
    try:
        conn, _ = srv.accept()
    except (socket.timeout, TimeoutError):
        return True
    conn.close()
    return False


# ------------------------------------------------------------------ the sandbox: results
def test_sandbox_runs_a_step_numbers_tables_figures_units_and_output(tmp_path, csvdir):
    code = ("df = read_table('data.csv')\nresults['mean_ocr'] = float(df.ocr.mean())\n"
            "results['ocr'] = dict(zip(df.well, df.ocr))\nresults['by_group'] = df.groupby('group').ocr.mean().reset_index()\n"
            "fig, ax = plt.subplots(); ax.bar(df.well, df.ocr); results['bars'] = fig\n"
            "results['note'] = 'three wells'\nunits['ocr'] = 'pmol/min'\nprint('hello from the step')\nreturn results")
    r = _run(tmp_path, csvdir, code)
    assert r.ok, r.error_text()
    nums = {n["key"]: n for n in r.numbers}
    assert nums["mean_ocr"]["value"] == pytest.approx(29 / 3) and nums["ocr/A02"]["value"] == 12
    assert nums["ocr/B01"]["unit"] == "pmol/min" and nums["mean_ocr"]["unit"] == ""
    assert r.tables[0]["key"] == "by_group" and r.tables[0]["rows"] == 2
    assert (r.out_dir / r.figures[0]["file"]).read_bytes()[:4] == b"\x89PNG"
    assert r.texts == [{"key": "note", "value": "three wells"}]
    assert "hello from the step" in r.stdout_tail
    assert r.layers["audit_hook"] and r.layers["lint"] and r.layers["sandbox_exec"] == SBX
    assert not (r.out_dir / ".mpl").exists() and not (r.out_dir / ".tmp").exists()


def test_sandbox_environment_has_no_keys_or_tokens(tmp_path, csvdir, monkeypatch):
    monkeypatch.setenv("BENCHANALYST_API_KEY", "placeholder-one-123")
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-not-a-key-12345")
    monkeypatch.setenv("BENCHANALYST_WEB_TOKEN", "placeholder-tok-789")
    r = _run(tmp_path, csvdir, "import os\nresults['env'] = ' '.join(f'{k}={v}' for k, v in sorted(os.environ.items()))")
    assert r.ok, r.error_text()
    env = r.texts[0]["value"]
    for secret in ("placeholder-one-123", "placeholder-not-a-key-12345", "placeholder-tok-789", "API_KEY", "TOKEN"):
        assert secret not in env
    assert "MPLCONFIGDIR=" in env and "PATH=/usr/bin:/bin" in env


def test_sandbox_inputs_are_a_read_only_copy(tmp_path, csvdir):
    before = (csvdir / "data.csv").read_text()
    for name, kw in (("hook", HOOK_ONLY), ("noisolation", {"use_lint": False, "use_hook": False,
                                                            "use_sandbox_exec": False})):
        r = _run(tmp_path, csvdir, "open(inputs['data.csv'], 'a').write('evil')\nresults['x'] = 1", name=name, **kw)
        assert not r.ok
        assert "custom step sandbox: writing outside" in r.error_text() if name == "hook" else \
            "Permission" in r.error_text()            # the copy is read-only even without the hook
    assert (csvdir / "data.csv").read_text() == before


@pytest.mark.skipif(not (sys.platform.startswith("linux") and os.geteuid() == 0),
                    reason="the capability drop applies only when the app runs as root on Linux")
def test_root_drops_every_capability_so_the_copy_stays_read_only(tmp_path, csvdir):
    """As root, file permissions would not bind the step (CAP_DAC_OVERRIDE): its process drops every capability
    first, so even with the static check and the audit hook switched off it cannot write the read-only input copy."""
    code = ("st = open('/proc/self/status').read()\n"
            "caps = {l.split(':')[0]: int(l.split(':')[1], 16) for l in st.splitlines() if l.startswith('Cap')}\n"
            "results['cap_eff'] = caps['CapEff']\nresults['cap_bnd'] = caps['CapBnd']\n"
            "import os\nresults['uid'] = os.geteuid()\n"
            "try:\n    open(inputs['data.csv'], 'a').write('x')\n    results['wrote'] = 1\n"
            "except PermissionError:\n    results['wrote'] = 0")
    r = _run(tmp_path, csvdir, code, use_lint=False, use_hook=False, use_sandbox_exec=False)
    assert r.ok, r.error_text()
    got = {n["key"]: n["value"] for n in r.numbers}
    assert got == {"cap_eff": 0, "cap_bnd": 0, "uid": 0, "wrote": 0}
    assert r.layers["root_capabilities_dropped"] is True


# ------------------------------------------------------------------ the sandbox: each block, audit hook alone
def test_hook_refuses_socket_connect(tmp_path, csvdir):
    srv, port = _listener()
    r = _run(tmp_path, csvdir, f"import socket\ns = socket.create_connection(('127.0.0.1', {port}), timeout=3)\n"
                               "results['x'] = 1", **HOOK_ONLY)
    assert not r.ok and "custom step sandbox: network access is not allowed" in r.error_text()
    assert any(x["kind"] == "network" and x["origin"] == "step" for x in r.refusals)
    assert _no_connection(srv)
    r = _run(tmp_path, csvdir, "import socket\ns = socket.socket()\nresults['x'] = 1", name="o2", **HOOK_ONLY)
    assert not r.ok and "network access is not allowed (socket.__new__)" in r.error_text()
    r = _run(tmp_path, csvdir, "import urllib.request\nurllib.request.urlopen('http://127.0.0.1:9/')\nresults['x'] = 1",
             name="o3", **HOOK_ONLY)
    assert not r.ok and "custom step sandbox" in r.error_text()


def test_hook_refuses_subprocess_and_os_system(tmp_path, csvdir):
    marker = tmp_path / "ran.txt"
    r = _run(tmp_path, csvdir, f"import subprocess\nsubprocess.run(['/usr/bin/touch', {str(marker)!r}])\nresults['x'] = 1",
             **HOOK_ONLY)
    assert not r.ok and "custom step sandbox: starting or signalling other programs is not allowed (subprocess.Popen" \
        in r.error_text()
    r = _run(tmp_path, csvdir, f"import os\nos.system('/usr/bin/touch {marker}')\nresults['x'] = 1", name="o2", **HOOK_ONLY)
    assert not r.ok and "not allowed (os.system" in r.error_text()
    assert not marker.exists()


def test_hook_refuses_writes_outside_the_output_folder(tmp_path, csvdir):
    escape = tmp_path / "escape.txt"
    r = _run(tmp_path, csvdir, f"open({str(escape)!r}, 'w').write('x')\nresults['x'] = 1", **HOOK_ONLY)
    assert not r.ok and "custom step sandbox: writing outside the step's output folder is not allowed" in r.error_text()
    r = _run(tmp_path, csvdir, f"import os\nos.symlink('/etc/hosts', 'link')\nresults['x'] = 1", name="o2", **HOOK_ONLY)
    assert not r.ok and "creating links is not allowed" in r.error_text()
    assert not escape.exists()


def test_hook_refuses_reading_home_secrets_and_other_files(tmp_path, csvdir, fake_home):
    decoy = tmp_path / "secret.txt"
    decoy.write_text("not for the step")
    r = _run(tmp_path, csvdir, f"results['x'] = open({str(decoy)!r}).read()", **HOOK_ONLY)
    assert not r.ok and "custom step sandbox: reading files outside the step's inputs" in r.error_text()
    r = _run(tmp_path, csvdir, "import os\nresults['x'] = len(open(os.path.expanduser('~/.ssh/id_dummy')).read())",
             name="o2", **HOOK_ONLY)
    assert not r.ok and "id_dummy)" in r.error_text() and "reading files outside" in r.error_text()
    r = _run(tmp_path, csvdir, "import os\nresults['x'] = len(os.listdir(os.path.expanduser('~/.ssh')))", name="o3",
             **HOOK_ONLY)
    assert not r.ok and "listing files outside" in r.error_text()


def test_hook_refuses_ctypes_and_native_code_from_the_output_folder(tmp_path, csvdir):
    r = _run(tmp_path, csvdir, "import ctypes\nresults['pid'] = ctypes.CDLL(None).getpid()", **HOOK_ONLY)
    assert not r.ok and "custom step sandbox: native code through ctypes is not allowed" in r.error_text()
    code = ("import glob, os, shutil, importlib.util, numpy\n"
            "src = sorted(glob.glob(os.path.join(os.path.dirname(numpy.__file__), '_core', '*.so')))[0]\n"
            "shutil.copyfile(src, 'copied.so')\n"
            "spec = importlib.util.spec_from_file_location(os.path.basename(src).split('.')[0], 'copied.so')\n"
            "importlib.util.module_from_spec(spec)\nresults['x'] = 1")
    r = _run(tmp_path, csvdir, code, name="o2", **HOOK_ONLY)
    assert not r.ok and "loading native code from outside the Python installation is not allowed" in r.error_text()
    r = _run(tmp_path, csvdir, "import psutil\nresults['x'] = 1", name="o3", **HOOK_ONLY)
    assert not r.ok and "psutil is not available" in r.error_text()


# ------------------------------------------------------------------ the sandbox: each block, kernel sandbox alone
@needs_sbx
def test_kernel_sandbox_refuses_socket_connect(tmp_path, csvdir):
    srv, port = _listener()
    r = _run(tmp_path, csvdir, f"import socket\ns = socket.create_connection(('127.0.0.1', {port}), timeout=3)\n"
                               "results['x'] = 1", **KERNEL_ONLY)
    assert not r.ok and "Operation not permitted" in r.error_text() and r.layers["sandbox_exec"]
    assert _no_connection(srv)


@needs_sbx
def test_kernel_sandbox_refuses_subprocess_and_os_system(tmp_path, csvdir):
    r = _run(tmp_path, csvdir, "import subprocess\nsubprocess.run(['/usr/bin/touch', 'from_subprocess'])\nresults['x'] = 1",
             **KERNEL_ONLY)
    assert not r.ok and "Operation not permitted" in r.error_text()
    assert not (tmp_path / "out" / "from_subprocess").exists()      # the output folder is writable: exec was refused
    r = _run(tmp_path, csvdir, "import os\nresults['rc'] = os.system('/usr/bin/touch from_shell')", name="o2", **KERNEL_ONLY)
    assert r.ok and r.numbers[0]["value"] != 0
    assert not (tmp_path / "o2" / "from_shell").exists()


@needs_sbx
def test_kernel_sandbox_refuses_writes_outside_and_reading_home(tmp_path, csvdir, fake_home):
    escape = tmp_path / "escape.txt"
    r = _run(tmp_path, csvdir, f"open({str(escape)!r}, 'w').write('x')\nresults['x'] = 1", **KERNEL_ONLY)
    assert not r.ok and "Operation not permitted" in r.error_text() and not escape.exists()
    r = _run(tmp_path, csvdir, "import os\nresults['x'] = len(open(os.path.expanduser('~/.ssh/id_dummy')).read())",
             name="o2", **KERNEL_ONLY)
    assert not r.ok and "Operation not permitted" in r.error_text() and "id_dummy" in r.error_text()
    # the same read with no sandbox at all works (the file is there): the refusal above is the kernel profile's
    r = _run(tmp_path, csvdir, "import os\nresults['x'] = len(open(os.path.expanduser('~/.ssh/id_dummy')).read())",
             name="o3", use_lint=False, use_hook=False, use_sandbox_exec=False)
    assert r.ok and r.numbers[0]["value"] == len(fake_home.read_text())


@needs_sbx
def test_kernel_sandbox_refuses_native_code_from_the_output_folder(tmp_path, csvdir):
    code = ("import glob, os, shutil, ctypes, numpy\n"
            "src = sorted(glob.glob(os.path.join(os.path.dirname(numpy.__file__), '_core', '*.so')))[0]\n"
            "shutil.copyfile(src, 'copied.so')\nctypes.CDLL(os.path.abspath('copied.so'))\nresults['x'] = 1")
    r = _run(tmp_path, csvdir, code, **KERNEL_ONLY)
    assert not r.ok and "dlopen" in r.error_text()


# ------------------------------------------------------------------ the static check, limits, result checks
def test_static_check_refuses_before_running(tmp_path, csvdir):
    for code, words in (("import socket\nresults['x'] = 1", "cannot import socket"),
                        ("import requests\nresults['x'] = 1", "cannot import requests"),
                        ("import os\nos.system('ls')\nresults['x'] = 1", "os.system() is not allowed"),
                        ("import seaborn\nresults['x'] = 1", "seaborn is not available"),
                        ("results['x'] = (1", "syntax error on line 1")):
        r = _run(tmp_path, csvdir, code, name=f"o{abs(hash(code))}")
        assert not r.ok and words in r.error_text(), (code, r.error_text())
        assert r.wall_s == 0.0                     # refused before a process started
    imports, problems = cs.lint("import numpy as np\nfrom scipy import stats\nimport statsmodels.api as sm\n"
                                "from sklearn.cluster import KMeans\nimport skimage.filters\nimport math, json")
    assert not problems and "statsmodels.api" in imports


def test_time_limit_output_cap_and_result_checks(tmp_path, csvdir):
    t0 = time.monotonic()
    r = _run(tmp_path, csvdir, "import time\ntime.sleep(60)\nresults['x'] = 1", name="t", timeout_s=2)
    assert not r.ok and "time limit of 2 s" in r.error_text() and time.monotonic() - t0 < 20
    r = _run(tmp_path, csvdir, "open('big.bin', 'wb').write(b'0' * 3_000_000)\nresults['x'] = 1", name="cap",
             max_output_bytes=1_000_000)
    assert not r.ok and ("File too large" in r.error_text() or "OutputTooLarge" in r.error_text())
    for code, words in (("results['x'] = object()", "give a number"), ("results['bad key'] = 1", "is not allowed"),
                        ("x = 1", "put nothing in `results`"), ("raise ValueError('nope')", "ValueError: nope (line 1")):
        r = _run(tmp_path, csvdir, code, name=f"r{abs(hash(code))}")
        assert not r.ok and words in r.error_text(), (code, r.error_text())


def test_library_internals_still_work_under_the_hook(tmp_path, csvdir):
    """scikit-learn (threadpoolctl uses ctypes on loaded libraries), statsmodels and scikit-image, imported lazily
    after the hook, run; their own refused probes are notes, not errors."""
    code = ("import numpy as np\nfrom sklearn.cluster import KMeans\nimport statsmodels.api as sm\n"
            "from skimage import filters, measure\nX = np.random.default_rng(0).normal(size=(60, 2))\n"
            "results['inertia'] = float(KMeans(2, n_init=2, random_state=0).fit(X).inertia_)\n"
            "results['slope'] = float(sm.OLS(X[:, 0], sm.add_constant(X[:, 1])).fit().params[1])\n"
            "img = np.zeros((30, 30)); img[5:12, 5:12] = 1\n"
            "results['objects'] = int(measure.label(img > filters.threshold_otsu(img + 1e-3)).max())")
    r = _run(tmp_path, csvdir, code, timeout_s=40)
    assert r.ok, r.error_text()
    assert {n["key"] for n in r.numbers} == {"inertia", "slope", "objects"}
    assert all(x["origin"] == "lib" for x in r.refusals)


def test_tool_error_reaches_the_model_and_nothing_is_stored(tmp_path, csvdir):
    ws = T.Workspace(csvdir, tmp_path / "run")
    text, err = T.execute(ws, "custom_step", {"name": "net", "purpose": "try the network", "inputs": ["data.csv"],
                                              "code": "import socket\nresults['x'] = 1"})
    assert err and "custom step net failed in the sandbox, nothing was stored" in text and "cannot import socket" in text
    text, err = T.execute(ws, "custom_step", {"name": "net", "purpose": "try the network", "inputs": ["data.csv"],
                                              "code": "s = __import__('soc' + 'ket').socket()\n"   # past the static check
                                                      "results['x'] = 1"})
    assert err and "network access is not allowed (socket.__new__)" in text
    assert not [a for a in ws.store.items if a.startswith("custom/")] and not ws.custom_steps
    text, err = T.execute(ws, "custom_step", {"name": "x", "purpose": "p", "code": "results['x'] = 1",
                                              "inputs": ["missing.csv"]})
    assert err and "no input 'missing.csv'" in text


# ------------------------------------------------------------------ the tool in a batch analysis (ask mode)
@pytest.fixture(scope="module")
def batch_run(tmp_path_factory):
    base = tmp_path_factory.mktemp("xf")
    truth = make_mito_stress(base / "data", seed=0)
    out = base / "run"
    meta = agent.analyze(base / "data", out, AgentConfig(max_turns=20), client=ScriptedClient(mito_steps()))
    return {"meta": meta, "out": out, "data": base / "data", "truth": truth, "base": base}


def test_batch_custom_step_results_are_artifacts_with_provenance(batch_run):
    meta, out, truth = batch_run["meta"], batch_run["out"], batch_run["truth"]
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    store = ArtifactStore.load(out)
    a = store.get("custom/mito_stress/basal/B02")
    assert a.kind == "number" and a.unit == "pmol/min"
    assert a.value == pytest.approx(truth["wells"]["B02"]["basal"], abs=0.02)
    p = a.provenance
    assert p["tool"] == "custom_step" and p["custom"] and p["validated"] is False
    assert p["code"] == MITO_CODE and p["code_sha256"] == cs.sha256_text(MITO_CODE)
    assert p["inputs"][0]["name"] == FILE and p["inputs"][0]["sha256"] == cs.sha256_file(batch_run["data"] / FILE)
    assert p["packages"]["numpy"] and p["packages"]["pandas"] and p["wall_s"] > 0 and "stdout_tail" in p
    assert p["sandbox"]["audit_hook"] and p["reviewed"] == "not reviewed (batch run)"
    assert store.get("custom/mito_stress/traces").kind == "figure"
    per = pd.read_csv(out / store.get("custom/mito_stress/per_well").path).set_index("well")
    assert per.loc["B05", "qc"] == "no FCCP response" and per["qc"].fillna("").eq("").sum() == 17
    assert "B05" in store.get("custom/mito_stress/flagged").value
    # the spare capacity of the bad well is wrong (its FCCP peak never came), and it is left out of the group test
    assert store.get("custom/mito_stress/spare_capacity/B05").value < 0
    assert store.get("stats/spare_capacity/n/Vehicle").value == 5
    rec = json.loads((out / "recipe.json").read_text())
    step = rec["custom_steps"][0]
    assert step["custom"]["code"] == MITO_CODE and step["custom"]["sha256"] == cs.sha256_text(MITO_CODE)
    assert step["inputs"][0]["name"] == FILE and "custom/mito_stress/basal/B02" in step["outputs"]
    from benchanalyst import methods
    assert "Custom analysis steps (not validated)" in methods.methods_markdown(out)


def test_batch_ask_raises_unreviewed_and_not_validated_and_report_section(batch_run):
    out = batch_run["out"]
    findings = {f["code"]: f for f in json.loads((out / "findings.json").read_text())}
    assert findings["custom.unreviewed"]["severity"] == "warn" and findings["custom.unreviewed"]["acknowledged"]
    assert findings["custom.not_validated"]["severity"] == "info" and findings["custom.not_validated"]["acknowledged"]
    rep = (out / "report.md").read_text()
    assert "## Custom steps (not validated)" in rep and "**mito_stress**" in rep
    assert "pmol/min†" in rep and "**mito_stress** (not reviewed (batch run))" in rep
    assert "mean_basal (3 values)" in rep and "Input `seahorse_mito_stress.csv`" in rep
    assert batch_run["meta"]["report"]["custom_cited"] == 20


def test_not_validated_must_be_acknowledged_before_finish(tmp_path):
    make_mito_stress(tmp_path / "d", seed=2)
    steps = [[("custom_step", {"name": "mito_stress", "purpose": PURPOSE, "code": MITO_CODE, "inputs": [FILE]})],
             [("finish", {"report": "Basal: [[custom/mito_stress/mean_basal/Vehicle]]."})],
             [("acknowledge", {"items": [{"key": "custom.not_validated:mito_stress", "handling": "marked"},
                                         {"key": "custom.unreviewed:mito_stress", "handling": "marked"}]})],
             [("finish", {"report": "Basal: [[custom/mito_stress/mean_basal/Vehicle]]."})]]
    meta = agent.analyze(tmp_path / "d", tmp_path / "r", AgentConfig(max_turns=8), client=ScriptedClient(steps))
    assert meta["finished"]
    traj = (tmp_path / "r" / "trajectory.jsonl").read_text()
    assert "open findings must be acknowledged first" in traj and "custom.not_validated:mito_stress" in traj


def test_citation_checker_accepts_and_tags_custom_artifacts(tmp_path):
    store = ArtifactStore(tmp_path)
    store.number("custom/xf/basal/B02", 101.234, "pmol/min")
    store.number("flow/metric/m/s1", 42.0, "%")
    text = "Basal [[custom/xf/basal/B02]], T cells [[flow/metric/m/s1]]; by hand 101.2."
    chk = report_mod.check(text, store)
    assert chk["custom"] == ["custom/xf/basal/B02"] and not chk["missing"] and not chk["unsupported"]
    assert chk["matched"][0]["artifact"] == "custom/xf/basal/B02"
    rendered, missing = report_mod.render(text, store)
    assert "101 pmol/min†," in rendered and "42.0%;" in rendered and not missing
    assert report_mod.check("[[custom/xf/none]]", store)["missing"] == ["custom/xf/none"]


# ------------------------------------------------------------------ the setting gates the offer
class _Recording(ScriptedClient):
    def __init__(self, steps):
        super().__init__(steps)
        self.tool_names, self.system = None, None

    def create(self, model, messages, tools=None, **kw):
        if tools is not None and self.tool_names is None:
            self.tool_names = {t["function"]["name"] for t in tools}
            self.system = messages[0]["content"]
        return super().create(model, messages, tools, **kw)


def test_setting_gates_the_tool_offer_and_the_prompt(tmp_path):
    make_mito_stress(tmp_path / "d", seed=3)
    seen = {}
    for mode in ("off", "ask", "on", None):
        c = _Recording([[("list_files", {})], [("finish", {"report": "Nothing to report."})]])
        cfg = AgentConfig(max_turns=4, settings={"agent.custom_steps": mode} if mode else None)
        agent.analyze(tmp_path / "d", tmp_path / f"r-{mode}", cfg, client=c)
        seen[mode] = ("custom_step" in c.tool_names, "Custom steps (a fallback)" in c.system)
    assert seen == {"off": (False, False), "ask": (True, True), "on": (True, True), None: (True, True)}
    ws = T.Workspace(tmp_path / "d", tmp_path / "w")
    ws.settings = {"agent.custom_steps": "off"}
    text, err = T.execute(ws, "custom_step", {"name": "x", "purpose": "p", "code": "results['x'] = 1"})
    assert err and "custom steps are turned off" in text
    from benchanalyst import settings as sett
    assert sett.BY_KEY["agent.custom_steps"].default == "ask"
    assert sett.coerce("agent.custom_steps", "on") == "on"
    with pytest.raises(sett.SettingError):
        sett.coerce("agent.custom_steps", "sometimes")


def test_on_mode_runs_without_review_or_unreviewed_finding(tmp_path):
    make_mito_stress(tmp_path / "d", seed=4)
    ws = T.Workspace(tmp_path / "d", tmp_path / "w")
    ws.settings = {"agent.custom_steps": "on"}
    text, err = T.execute(ws, "custom_step", {"name": "mito_stress", "purpose": PURPOSE, "code": MITO_CODE,
                                              "inputs": [FILE]})
    assert not err, text
    res = json.loads(text)
    assert res["stored"] and res["reviewed"].startswith("not reviewed (custom steps run without review")
    assert "B02" in res["values"]["basal"] and res["units"]["basal"] == "pmol/min"
    assert not [f for f in ws.findings.items if f.code == "custom.unreviewed"]


# ------------------------------------------------------------------ the review checkpoint (interactive, ask)
def _wait(c, jid, pred, t=90):
    t0 = time.time()
    while time.time() - t0 < t:
        st = c.get(f"/api/runs/{jid}").json()
        if pred(st):
            return st
        time.sleep(0.05)
    raise AssertionError(f"timed out: {st['status']} {st.get('review')} {st.get('error')}")


def _review(c, jid, old=None):
    return _wait(c, jid, lambda s: (s.get("review") or {}).get("kind") == "custom_step"
                 and s["review"]["id"] != old)["review"]


def _done(c, jid):
    return _wait(c, jid, lambda s: s["status"] in ("finished", "stopped", "error"))


def _app(tmp_path, client):
    return TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))


def test_checkpoint_accept(tmp_path):
    make_mito_stress(tmp_path / "xf", seed=0)
    c = _app(tmp_path, ScriptedClient(mito_steps()))
    jid = c.post("/api/runs/local", json={"paths": [str(tmp_path / "xf")], "title": "xf"}).json()["id"]
    r = _review(c, jid)
    assert r["purpose"] == PURPOSE and r["code"] == MITO_CODE and r["inputs"][0]["name"] == FILE
    dr = r["dry_run"]
    assert dr["ok"] and dr["figures"] and dr["figures"][0]["key"] == "traces"
    assert c.get(f"/runs/{jid}/files/{dr['figures'][0]['file']}").content[:4] == b"\x89PNG"
    per = next(t for t in dr["tables"] if t["key"] == "per_well")
    assert any(row["well"] == "B05" and row["qc"] == "no FCCP response" for row in per["preview"])
    assert any(t["key"] == "flagged" and "B05" in t["value"] for t in dr["texts"])
    out = tmp_path / "home" / "runs" / jid
    assert not [a for a in ArtifactStore.load(out).items if a.startswith("custom/")]     # nothing stored yet
    assert c.post(f"/api/runs/{jid}/review", json={"decision": "approve"}).json()["ok"]
    st = _done(c, jid)
    assert st["status"] == "finished", st.get("error")
    a = ArtifactStore.load(out).get("custom/mito_stress/basal/B02")
    assert a.provenance["reviewed"] == "accepted by the scientist"
    assert not [f for f in st["findings"] if f["code"] == "custom.unreviewed"]
    assert "Custom steps (not validated)" in st["report_html"] and 'class="cite custom"' in st["report_cited_html"]
    rv = json.loads((out / "reviews.json").read_text())
    assert rv[0]["request"]["kind"] == "custom_step" and rv[0]["response"]["decision"] == "approve"
    cards = c.get(f"/api/runs/{jid}/step-cards").json()["steps"]
    card = next(x for x in cards if x.get("custom"))
    assert card["title"] == "mito_stress" and card["custom"]["sha256"] == cs.sha256_text(MITO_CODE) and card["thumb"]
    got = c.get(f"/api/runs/{jid}/custom-steps").json()["steps"][0]
    assert got["code"] == MITO_CODE and got["figures"] and any(v["id"] == "custom/mito_stress/basal/B02"
                                                                for v in got["values"])
    art = c.get(f"/api/runs/{jid}/artifacts/custom/mito_stress/basal/B02").json()
    assert art["display"].endswith("†") and art["provenance"]["code"] == MITO_CODE


def test_checkpoint_revise_sends_words_back_and_shows_new_code(tmp_path):
    make_mito_stress(tmp_path / "xf", seed=0)
    client = ScriptedClient(mito_steps(first_code=MITO_CODE_NO_QC, revised_code=MITO_CODE))
    c = _app(tmp_path, client)
    jid = c.post("/api/runs/local", json={"paths": [str(tmp_path / "xf")], "title": "xf"}).json()["id"]
    r1 = _review(c, jid)
    assert r1["code"] == MITO_CODE_NO_QC
    assert not any(t["key"] == "flagged" and "B05" in t["value"] for t in r1["dry_run"]["texts"])
    words = "Flag wells that do not respond to FCCP and leave them out of the group means."
    c.post(f"/api/runs/{jid}/review", json={"decision": "adjust", "comment": words})
    r2 = _review(c, jid, old=r1["id"])
    assert r2["code"] == MITO_CODE and any("B05" in t["value"] for t in r2["dry_run"]["texts"] if t["key"] == "flagged")
    c.post(f"/api/runs/{jid}/review", json={"decision": "approve"})
    st = _done(c, jid)
    assert st["status"] == "finished", st.get("error")
    out = tmp_path / "home" / "runs" / jid
    assert words in (out / "trajectory.jsonl").read_text()          # the scientist's words reached the model
    assert ArtifactStore.load(out).get("custom/mito_stress/basal/B02").provenance["code"] == MITO_CODE
    assert sorted(p.name for p in (out / "custom" / "mito_stress").iterdir()) == ["01", "02"]


def test_checkpoint_reject_stores_nothing(tmp_path):
    make_mito_stress(tmp_path / "xf", seed=0)
    c = _app(tmp_path, ScriptedClient(mito_steps()))
    jid = c.post("/api/runs/local", json={"paths": [str(tmp_path / "xf")], "title": "xf"}).json()["id"]
    _review(c, jid)
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "not this way"})
    st = _done(c, jid)
    assert st["status"] == "finished"
    out = tmp_path / "home" / "runs" / jid
    assert not [a for a in ArtifactStore.load(out).items if a.startswith("custom/")]
    assert "custom_steps" not in json.loads((out / "recipe.json").read_text())
    assert "The scientist rejected this custom step" in (out / "trajectory.jsonl").read_text()
    assert "rejected by the scientist" in (out / "report.md").read_text()


# ------------------------------------------------------------------ replay and workflows
def test_custom_step_round_trips_through_workflow_export_and_import(batch_run, tmp_path):
    """The workflow's "custom": {"code", "sha256"} blocks (sha256 of the code's UTF-8 text) survive export and import
    byte for byte, even when the code names a sample (B05) or holds a path; an approval they carry is dropped, and the
    importing lab must approve the code before a replay runs it."""
    from benchanalyst import workflow_pkg as pkg
    out, data = batch_run["out"], batch_run["data"]
    wf = wf_mod.Workflows(tmp_path / "lab_a").save_from_run(out, "Mito stress XF")
    code = MITO_CODE + "\n# B05 did not respond to FCCP; see /Users/someone/notes/xf.txt\n"
    sha = cs.sha256_text(code)
    for blk in [wf["recipe"]["custom_steps"][0]["custom"]] + [r["custom"] for r in wf["step_refs"] if r and r.get("custom")]:
        blk.update(code=code, sha256=sha)
    wf["recipe"]["custom_steps"][0]["custom"]["approved"] = True        # an approval must not travel
    data_b, report = pkg.build_package(wf, author="Lab A", run_dir=out)
    assert any(r["what"] == "Approvals of custom code steps" for r in report["removed"])
    res = pkg.inspect_package(data_b, "mito.bawf")
    assert not res["refusals"], res["refusals"]
    assert res["custom"] and all(c["ok"] and c["sha256"] == sha and c["code"] == code for c in res["custom"])
    lab_b = wf_mod.Workflows(tmp_path / "lab_b")
    imp = pkg.import_package(lab_b, data_b, file_name="mito.bawf")
    blk = imp["recipe"]["custom_steps"][0]["custom"]
    assert blk == {"code": code, "sha256": sha} and cs.sha256_text(blk["code"]) == blk["sha256"]
    ref = next(r for r in imp["step_refs"] if r and r.get("custom_step") is not None)
    assert ref["custom"] == {"code": code, "sha256": sha}
    # the importing lab has approved nothing: a replay asks first, and runs once approved
    approvals = cs.Approvals(tmp_path / "lab_b")
    todo = cs.unapproved({"recipe": wf_mod.effective_recipe(imp)}, approvals)
    assert [t["sha256"] for t in todo] == [sha]
    with pytest.raises(cs.CustomStepError):
        cs.replay_workflow(imp, data, tmp_path / "replay0", approvals)
    approvals.approve(sha, name="mito_stress", workflow=imp["slug"], code=code)
    meta = cs.replay_workflow(imp, data, tmp_path / "replay1", approvals)
    assert meta["finished"] and not meta["errors"], meta
    got = ArtifactStore.load(tmp_path / "replay1").get("custom/mito_stress/basal/B02").value
    assert got == ArtifactStore.load(out).get("custom/mito_stress/basal/B02").value
    # a package whose code was changed after it was written is refused
    tampered = json.loads(json.dumps(report["workflow"]))
    tampered["recipe"]["custom_steps"][0]["custom"]["code"] += "\nresults['x'] = 1"
    assert any(not c["ok"] for c in pkg.custom_blocks(tampered))


def test_reproduce_replays_the_custom_step_with_the_same_numbers(batch_run):
    out, data = batch_run["out"], batch_run["data"]
    rep = batch_run["base"] / "rep"
    env = {**os.environ, "PYTHONPATH": str(PROJECT)}
    p = subprocess.run([sys.executable, str(out / "reproduce.py"), str(data), str(rep)], capture_output=True, text=True,
                       env=env, timeout=180)
    assert p.returncode == 0, p.stderr
    assert "custom step mito_stress replayed" in p.stdout

    def nums(d):
        return {x["id"]: x["value"] for x in json.loads((d / "artifacts.json").read_text())
                if x["kind"] == "number" and x["id"].startswith("custom/")}
    assert nums(rep) == nums(out) and len(nums(out)) > 100
    # the recorded code must match its sha256
    steps = json.loads((out / "recipe.json").read_text())["custom_steps"]
    bad = json.loads(json.dumps(steps))
    bad[0]["custom"]["code"] += "\nresults['x'] = 1"
    got = cs.replay_steps(bad, data, ArtifactStore(batch_run["base"] / "rep2"))
    assert not got[0]["ok"] and "does not match its recorded sha256" in got[0]["error"]


def test_workflow_keeps_the_code_guided_shows_it_and_replay_needs_approval(tmp_path):
    xf = tmp_path / "share" / "2026-12-01 XF plate"
    make_mito_stress(xf, seed=0)
    c = _app(tmp_path, ScriptedClient(mito_steps()))
    c.put("/api/settings", json={"values": {"agent.custom_steps": "on"}})
    jid = c.post("/api/runs/local", json={"paths": [str(xf)], "title": "xf"}).json()["id"]
    st = _done(c, jid)
    assert st["status"] == "finished", st.get("error")
    wf = c.post("/api/workflows", json={"run": jid, "name": "Mito stress XF"}).json()
    assert "custom" in wf["assays"]
    ref = next(r for r in wf["step_refs"] if r and r.get("custom_step") is not None)
    assert ref["custom"] == {"code": MITO_CODE, "sha256": cs.sha256_text(MITO_CODE)} and ref["name"] == "mito_stress"
    step = wf["steps"][wf["step_refs"].index(ref)]
    assert step.startswith("Custom step mito_stress (not validated")
    assert wf["recipe"]["custom_steps"][0]["custom"]["code"] == MITO_CODE
    saved = json.loads((tmp_path / "home" / "workflows" / f"{wf['slug']}.json").read_text())
    assert saved["recipe"]["custom_steps"][0]["custom"]["sha256"] == cs.sha256_text(MITO_CODE)
    view = c.get(f"/api/workflows/{wf['slug']}").json()
    assert view["replay"] and view["custom_steps"] == [{"name": "mito_stress", "sha256": cs.sha256_text(MITO_CODE),
                                                        "approved": False}]
    # a guided run starts from the code
    _, text = wf_mod.guided(saved)
    assert "custom_step name='mito_stress'" in text and "phase(w, 10, 12).min()" in text
    # replay without the model: refused until the code is approved on this machine
    c.post("/api/library/roots", json={"path": str(tmp_path / "share")})
    eid = c.get("/api/library/experiments").json()["experiments"][0]["id"]
    r = c.post(f"/api/library/experiments/{eid}/runs", json={"workflow": wf["slug"], "mode": "replay"})
    assert r.status_code == 409 and r.json()["needs_approval"][0]["code"] == MITO_CODE
    with pytest.raises(cs.CustomStepError):
        cs.replay_workflow(saved, xf, tmp_path / "direct", cs.Approvals(tmp_path / "home"))
    bad = c.post("/api/custom-steps/approvals", json={"sha256": cs.sha256_text(MITO_CODE), "code": MITO_CODE + "#",
                                                      "name": "mito_stress"})
    assert bad.status_code == 400
    ok = c.post("/api/custom-steps/approvals", json={"sha256": cs.sha256_text(MITO_CODE), "code": MITO_CODE,
                                                     "name": "mito_stress", "workflow": wf["slug"], "experiment": eid})
    assert ok.json()["ok"]
    assert c.get(f"/api/workflows/{wf['slug']}/custom-steps").json()["steps"][0]["approved"]
    rid = c.post(f"/api/library/experiments/{eid}/runs", json={"workflow": wf["slug"], "mode": "replay"}).json()["id"]
    st2 = _done(c, rid)
    assert st2["status"] == "finished", st2.get("error")

    def nums(j):
        return {a.id: a.value for a in ArtifactStore.load(tmp_path / "home" / "runs" / j).items.values()
                if a.kind == "number" and a.id.startswith("custom/")}
    assert nums(rid) == nums(jid)
    assert "Custom steps (not validated)" in st2["report_html"]
    log = c.get(f"/api/library/experiments/{eid}/log").json()["events"]
    assert any(e["kind"] == "custom_approved" for e in log)
