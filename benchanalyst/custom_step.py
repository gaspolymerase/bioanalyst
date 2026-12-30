"""Custom analysis steps: a short Python function the model writes for data no built-in tool covers, run in a sandbox,
with its outputs stored as artifacts (custom/<name>/<key>) that the report can cite like any other.

The built-in tools stay the way to analyse data: they are vetted, and the evaluation showed the same model doing much
worse in plain Python than with tools (flow F1 0.48-0.71 against about 0.96). A custom step is a fallback for what no
tool covers, and its results say so everywhere: the provenance of every value holds the code, its sha256, the input
files' sha256, the package versions, the wall time and the end of its output; a report that cites one gets a
"Custom steps (not validated)" section and the finding custom.not_validated to acknowledge.

Policy (setting agent.custom_steps): off (the tool is not offered), ask (default: an interactive run stops at a review
card before the first run of each step's code: purpose, code, inputs and the outputs and figure of a dry run; Accept,
Revise with words that go back to the model, or Reject; a batch run runs the step and raises custom.unreviewed), on
(runs without review). Replaying a workflow's custom code without the model needs the code's sha256 approved on this
machine (Approvals, <home>/custom_approvals.json).

The sandbox (custom_runner.py, one process per run), defence in depth:

What it guarantees, everywhere:
- the step runs in its own process of the run's venv Python started with -I (no PYTHON* variables, no user
  site-packages, the script's folder not on the path) and -B, with an environment built from nothing: PATH, HOME, a
  temporary folder inside the output folder, the matplotlib folder and thread-count variables; no API keys or tokens;
- its inputs are copies in a temporary folder made read-only; its working folder is a fresh output folder;
- when the app runs as root (a Linux container), the step's process first drops every capability (bounding set,
  effective and permitted sets, no new privileges), so file permissions bind it as they bind an ordinary user and
  the read-only input copy stays read-only; if the capabilities cannot be dropped the step does not run;
- a wall-clock limit (agent.custom_step_timeout_s, 60 s by default; the process group is killed), a per-file size
  limit (RLIMIT_FSIZE) and a total output cap checked afterwards, a CPU-time backstop, no core files;
- the parent trusts nothing the child writes: results are read from a manifest and checked again (keys, types,
  sizes, that tables parse and figures are PNGs inside the output folder) before anything is stored;
- an audit hook (sys.addaudithook, cannot be removed) refuses socket creation/connect/lookups and urllib/http/ftp/
  smtp requests; subprocess, os.system, exec, spawn, fork and kill; ctypes from the step's code, native libraries
  from outside the Python install, cffi and psutil; writes outside the output folder and links; reads and listings
  outside the input copy, the output folder and the Python and site-packages trees; settrace/setprofile and
  gc.get_objects/get_referrers. Each refusal is a PermissionError (ImportError for imports) with a sentence the model
  reads, and is reported even when the code catches it;
- a static check refuses code that imports anything but the allowed packages and the standard library, or that
  imports network/process/native modules, before it runs.

What macOS adds when /usr/bin/sandbox-exec works (probed once, recorded with every result; it falls back to the
layers above when it does not): a kernel sandbox profile that denies all network, all file writes outside the
output folder, reads of file contents under the home folder and /Volumes except the Python install, the input copy
and the output folder, executing other programs, and mapping executable code from anywhere but the system and the
Python install.

What is NOT guaranteed:
- the audit hook is a tripwire for ordinary code, not a security boundary against code written to defeat it (PEP
  578 says so): code in the same interpreter can corrupt memory (numpy's as_strided reads and writes raw memory),
  and a library function called with the step's arguments may do what the step could not. Without sandbox-exec
  (Linux, Windows, or a macOS where it fails) that is the only layer for network, reads and writes;
- reads outside the home folder (/tmp, other temporary folders, world-readable system files) are refused by the
  hook only;
- memory is not limited (macOS does not enforce RLIMIT_AS); a step can use a lot of memory until the time limit;
- threads are allowed; joblib/multiprocessing parallelism is not (no processes): use n_jobs=1;
- the numbers are only as right as the code: the sandbox makes a step contained and replayable, not validated.
"""

import ast
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

RUNNER = Path(__file__).with_name("custom_runner.py")
MODES = ("off", "ask", "on")
DEFAULT_MODE = "ask"
DEFAULT_TIMEOUT_S = 60
MAX_OUTPUT_BYTES = 50 * 2 ** 20
MAX_CODE_CHARS = 20_000
MAX_INPUTS = 20
MAX_INPUT_BYTES = 500 * 2 ** 20
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
ALLOWED_PACKAGES = {"numpy": "numpy", "pandas": "pandas", "scipy": "scipy", "statsmodels": "statsmodels",
                    "sklearn": "scikit-learn", "skimage": "scikit-image", "matplotlib": "matplotlib"}
# what the static check refuses before running (the runner's hook refuses them again at run time)
FORBIDDEN_MODULES = {"socket", "_socket", "ssl", "subprocess", "_posixsubprocess", "multiprocessing", "ctypes",
                     "_ctypes", "cffi", "urllib.request", "urllib.response", "http", "http.client", "http.server",
                     "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "socketserver", "xmlrpc", "webbrowser",
                     "asyncio", "pty", "psutil", "requests", "urllib3", "httpx", "aiohttp", "concurrent.futures.process",
                     "dbm", "shelve", "importlib.machinery"}
FORBIDDEN_CALLS = {"os.system", "os.popen", "os.fork", "os.forkpty", "os.kill", "os.killpg", "os.posix_spawn",
                   "os.posix_spawnp", "os.execv", "os.execve", "os.execl", "os.execle", "os.execlp", "os.execlpe",
                   "os.execvp", "os.execvpe", "os.spawnl", "os.spawnle", "os.spawnlp", "os.spawnlpe", "os.spawnv",
                   "os.spawnve", "os.spawnvp", "os.spawnvpe", "os.symlink", "os.link"}
THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
               "NUMBA_NUM_THREADS")
NOT_VALIDATED = ("These values come from code written during this analysis, not from a validated BioAnalyst tool. "
                 "Cite them as [[custom/<step>/<key>]]; the report gets a 'Custom steps (not validated)' section, and "
                 "the finding custom.not_validated must be acknowledged before finish.")
OFF_TEXT = ("custom steps are turned off in this lab's settings (agent.custom_steps = off): use the built-in tools, "
            "or say in the report what could not be computed")
APPROVALS_FILE = "custom_approvals.json"


class CustomStepError(ValueError):
    pass


# ------------------------------------------------------------------ hashes and versions
def sha256_text(s):
    return hashlib.sha256(str(s).encode()).hexdigest()


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_VERSIONS = None


def package_versions():
    """The allowed packages' versions in this venv (the runner runs under the same Python)."""
    global _VERSIONS
    if _VERSIONS is None:
        import importlib.metadata as md
        out = {"python": sys.version.split()[0]}
        for dist in ALLOWED_PACKAGES.values():
            try:
                out[dist] = md.version(dist)
            except md.PackageNotFoundError:
                out[dist] = None
        _VERSIONS = out
    return dict(_VERSIONS)


# ------------------------------------------------------------------ the static check
def lint(code, extra_modules=()):
    """(imported modules, problems): a syntax error, or imports and calls custom steps may not use. extra_modules: the
    import names of the scientist's approved extra packages (extensions.py)."""
    extra = set(extra_modules or ())
    try:
        tree = ast.parse(code, "<custom step>")
    except SyntaxError as e:
        return [], [f"syntax error on line {e.lineno}: {e.msg}" + (f" ({(e.text or '').strip()[:120]})" if e.text else "")]
    mods, problems = [], []
    stdlib = set(getattr(sys, "stdlib_module_names", ()))
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for n in names:
            top = n.split(".")[0]
            if n not in mods and not (isinstance(node, ast.ImportFrom) and n != node.module):
                mods.append(n)
            if n in FORBIDDEN_MODULES or top in FORBIDDEN_MODULES:
                problems.append(f"line {node.lineno}: custom steps cannot import {n} (no network, no other programs, "
                                "no native code)")
            elif top not in ALLOWED_PACKAGES and top not in stdlib and top not in extra and (
                    not isinstance(node, ast.ImportFrom) or n == node.module):
                problems.append(f"line {node.lineno}: {n} is not available; custom steps use numpy, pandas, scipy, "
                                "statsmodels, scikit-learn (sklearn), scikit-image (skimage), matplotlib and the "
                                "standard library" + (f", and the approved extra packages ({', '.join(sorted(extra))})"
                                                      if extra else "; request_package asks the scientist to add a "
                                                      "package from PyPI"))
        if isinstance(node, ast.Call):
            f = node.func
            dotted = None
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                dotted = f"{f.value.id}.{f.attr}"
            if dotted in FORBIDDEN_CALLS:
                problems.append(f"line {node.lineno}: {dotted}() is not allowed in custom steps")
            if isinstance(f, ast.Name) and f.id == "__import__" and node.args and isinstance(node.args[0], ast.Constant) \
                    and str(node.args[0].value).split(".")[0] in FORBIDDEN_MODULES:
                problems.append(f"line {node.lineno}: custom steps cannot import {node.args[0].value}")
    return mods, list(dict.fromkeys(problems))


# ------------------------------------------------------------------ root on Linux: drop every capability first
DROP_ROOT = """# custom-step launcher: started as root, it drops every capability, then runs the step's runner
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
class Hdr(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]
class Data(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]
try:
    last = int(open("/proc/sys/kernel/cap_last_cap").read())
except (OSError, ValueError):
    last = 63
for cap in range(last + 1):
    libc.prctl(24, cap, 0, 0, 0)                     # PR_CAPBSET_DROP: an exec cannot give them back
libc.capset(ctypes.byref(Hdr(0x20080522, 0)), (Data * 2)())   # no effective, permitted or inheritable capability
libc.prctl(47, 4, 0, 0, 0)                           # PR_CAP_AMBIENT_CLEAR_ALL
libc.prctl(38, 1, 0, 0, 0)                           # PR_SET_NO_NEW_PRIVS
status = open("/proc/self/status").read()
left = {k: int(v, 16) for k, v in (ln.split(":") for ln in status.splitlines() if ln.startswith(("CapEff", "CapPrm",
                                                                                                 "CapBnd")))}
if any(left.values()):
    sys.stderr.write("custom step sandbox: running as root and the capabilities could not be dropped "
                     f"({left}); the step was not run. Run BioAnalyst as an ordinary user.\\n")
    sys.exit(97)
os.execv(sys.argv[1], sys.argv[1:])
"""


def _drop_root_needed():
    """True when the step's process must drop root's capabilities first: Linux, effective user root."""
    return sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0


# ------------------------------------------------------------------ the kernel sandbox (macOS)
_SBX = None


def sandbox_exec_status():
    """{"available": bool, "note": str}: does /usr/bin/sandbox-exec run a profile on this machine (probed once)."""
    global _SBX
    if _SBX is None:
        if sys.platform != "darwin" or not os.path.exists(SANDBOX_EXEC):
            _SBX = {"available": False, "note": "sandbox-exec is not available on this system; the audit hook and "
                                                "the process limits are the sandbox"}
        else:
            try:
                r = subprocess.run([SANDBOX_EXEC, "-p", "(version 1)(allow default)(deny network*)", "/usr/bin/true"],
                                   capture_output=True, timeout=10)
                ok = r.returncode == 0
                _SBX = {"available": ok, "note": "kernel sandbox profile applied (sandbox-exec)" if ok else
                        f"sandbox-exec failed here (exit {r.returncode}: {r.stderr.decode(errors='replace')[:120]}); "
                        "the audit hook and the process limits are the sandbox"}
            except (OSError, subprocess.SubprocessError) as e:
                _SBX = {"available": False, "note": f"sandbox-exec could not run ({e}); the audit hook and the process "
                                                    "limits are the sandbox"}
    return dict(_SBX)


SBX_PROFILE = """(version 1)
(allow default)
(deny network*)
(deny process-exec*)
(allow process-exec (subpath (param "PYROOT")) (subpath (param "VENV")))
(deny file-write*)
(allow file-write* (subpath (param "OUT")))
(allow file-write-data (literal "/dev/null") (literal "/dev/dtracehelper"))
(deny file-read* (subpath (param "HOME")) (subpath "/Volumes"))
(allow file-read-metadata)
(allow file-read* (subpath (param "PYROOT")) (subpath (param "VENV")) (subpath (param "WORK")) (subpath (param "OUT"))
       (subpath (param "EXT")))
(deny file-map-executable)
(allow file-map-executable (subpath "/System") (subpath "/usr/lib") (subpath "/Library/Apple")
       (subpath (param "PYROOT")) (subpath (param "VENV")) (subpath (param "EXT")))
"""


def _python_trees():
    roots = []
    for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, getattr(sys, "base_exec_prefix", sys.base_prefix)):
        for q in (p, os.path.realpath(p)):
            if q and q not in roots:
                roots.append(q)
    import site
    for p in site.getsitepackages():
        for q in (p, os.path.realpath(p)):
            if q and q not in roots and not any(q.startswith(r + "/") for r in roots):
                roots.append(q)
    return roots


_FONTLIST = None


def _mpl_fontlists():
    """matplotlib's font cache files from this process's cache folder, copied into each step's matplotlib folder so
    that the sandboxed process does not rebuild it (that runs a system program and reads system font folders)."""
    global _FONTLIST
    if _FONTLIST is None:
        try:
            import matplotlib
            d = Path(matplotlib.get_cachedir())
            found = sorted(d.glob("fontlist-v*.json"))
            if not found:
                import matplotlib.font_manager  # noqa: F401 - builds the cache here, outside the sandbox
                found = sorted(d.glob("fontlist-v*.json"))
            _FONTLIST = found
        except Exception:  # noqa: BLE001 - the runner then builds its own (it may fail; the error says so)
            _FONTLIST = []
    return list(_FONTLIST)


# ------------------------------------------------------------------ running one step
@dataclass
class SandboxRun:
    ok: bool
    error: dict | None
    out_dir: Path
    numbers: list = field(default_factory=list)      # {key, value, unit}
    texts: list = field(default_factory=list)        # {key, value}
    tables: list = field(default_factory=list)       # {key, file (relative to out_dir), rows, cols, columns}
    figures: list = field(default_factory=list)      # {key, file}
    stdout_tail: str = ""
    refusals: list = field(default_factory=list)
    wall_s: float = 0.0
    python: str = ""
    layers: dict = field(default_factory=dict)
    timed_out: bool = False
    imports: list = field(default_factory=list)

    def error_text(self):
        if self.ok:
            return ""
        e = self.error or {}
        where = f" (line {e['line']}: {e.get('code', '')})" if e.get("line") else ""
        text = f"{e.get('type', 'Error')}: {e.get('message', 'the step failed')}{where}"
        step_ref = [r["message"] for r in self.refusals if r.get("origin") == "step"]
        if step_ref and not any(m in text for m in step_ref):
            text += ". Refused by the sandbox: " + "; ".join(dict.fromkeys(step_ref))
        return text


def _check_key(k):
    if not isinstance(k, str) or not k or len(k) > 200:
        return False
    from .artifacts import ID_RE
    return bool(ID_RE.match(k)) and ".." not in k.split("/")


def _inside(p, root):
    try:
        Path(p).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def _dir_size(d, skip=(".mpl",)):
    total, n = 0, 0
    for root, dirs, files in os.walk(d):
        dirs[:] = [x for x in dirs if x not in skip]
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
                n += 1
            except OSError:
                pass
    return total, n


def run_in_sandbox(code, inputs, out_dir, *, timeout_s=DEFAULT_TIMEOUT_S, max_output_bytes=MAX_OUTPUT_BYTES,
                   python=None, use_lint=True, use_hook=True, use_sandbox_exec=None, extensions=None):
    """Run `code` (a function body) on `inputs` ({name the code uses: source file}) in a fresh `out_dir`.

    use_lint / use_hook / use_sandbox_exec switch single layers off so that the tests can prove each layer refuses on
    its own; the tool never passes them (None = sandbox-exec when it works here)."""
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise CustomStepError(f"the output folder {out_dir} is not empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_dir = out_dir.resolve()
    sbx = sandbox_exec_status()
    want_sbx = sbx["available"] if use_sandbox_exec is None else (use_sandbox_exec and sbx["available"])
    layers = {"process": True, "env_stripped": True, "inputs_read_only": True, "lint": bool(use_lint),
              "audit_hook": bool(use_hook), "sandbox_exec": bool(want_sbx),
              "sandbox_exec_note": sbx["note"] if want_sbx or use_sandbox_exec is None else "switched off",
              "timeout_s": timeout_s, "max_output_mb": round(max_output_bytes / 2 ** 20, 1)}
    ext_paths = [str(Path(x).resolve()) for x in ((extensions or {}).get("paths") or [])]
    imports, problems = lint(code, (extensions or {}).get("modules") or ())
    if ext_paths:
        layers["extensions"] = (extensions or {}).get("pins") or []
    if use_lint and problems:
        return SandboxRun(False, {"type": "Refused", "message": "; ".join(problems)}, out_dir, layers=layers,
                          imports=imports)
    work = Path(tempfile.mkdtemp(prefix="ba-custom-"))
    try:
        in_dir = work / "inputs"
        in_dir.mkdir()
        names = {}
        total = 0
        for name, src in (inputs or {}).items():
            fname = Path(str(name)).name
            if not fname or fname.startswith(".") or fname in names.values():
                raise CustomStepError(f"input name {name!r} is not a plain, unique file name")
            src = Path(src)
            if not src.is_file():
                raise CustomStepError(f"no input file {name!r}")
            total += src.stat().st_size
            if total > MAX_INPUT_BYTES:
                raise CustomStepError(f"the inputs are larger than {MAX_INPUT_BYTES // 2 ** 20} MB")
            shutil.copyfile(src, in_dir / fname)
            os.chmod(in_dir / fname, 0o444)
            names[str(name)] = fname
        os.chmod(in_dir, 0o555)
        for sub in (".mpl", ".tmp"):
            (out_dir / sub).mkdir()
        for f in _mpl_fontlists():
            shutil.copyfile(f, out_dir / ".mpl" / f.name)
        runner = work / "custom_runner.py"
        shutil.copyfile(RUNNER, runner)
        trees = _python_trees()
        native = trees + ["/usr/lib", "/System/Library", "/Library/Apple"]
        spec = {"code": code, "in_dir": str(in_dir.resolve()), "out_dir": str(out_dir), "inputs": names,
                "read_roots": [str(in_dir.resolve()), str(work.resolve() / "inputs")] + trees + ext_paths,
                "native_roots": native + ext_paths, "max_file_bytes": int(max_output_bytes),
                "cpu_s": int(max(120, timeout_s * 20)), "hook": bool(use_hook), "timeout_s": timeout_s,
                "extra_paths": ext_paths}
        spec_path = work / "spec.json"
        spec_path.write_text(json.dumps(spec))
        os.chmod(spec_path, 0o444)
        os.chmod(runner, 0o444)
        py = python or sys.executable
        cmd = [py, "-I", "-B", str(runner), str(spec_path)]
        if _drop_root_needed():
            launcher = work / "drop_root.py"
            launcher.write_text(DROP_ROOT)
            os.chmod(launcher, 0o444)
            cmd = [py, "-I", "-B", str(launcher)] + cmd
            layers["root_capabilities_dropped"] = True
        if want_sbx:
            home = os.path.realpath(os.path.expanduser("~"))
            ext = os.path.realpath(os.path.commonpath(ext_paths)) if ext_paths else str(work.resolve())
            cmd = [SANDBOX_EXEC, "-D", f"OUT={out_dir}", "-D", f"HOME={home}",
                   "-D", f"PYROOT={os.path.realpath(sys.base_prefix)}", "-D", f"VENV={os.path.realpath(sys.prefix)}",
                   "-D", f"WORK={work.resolve()}", "-D", f"EXT={ext}", "-p", SBX_PROFILE] + cmd
        env = {"PATH": "/usr/bin:/bin", "HOME": os.path.expanduser("~"), "TMPDIR": str(out_dir / ".tmp"),
               "MPLCONFIGDIR": str(out_dir / ".mpl"), "MPLBACKEND": "Agg", "LANG": "en_US.UTF-8",
               "LC_ALL": "en_US.UTF-8"}
        env.update({k: os.environ[k] for k in THREAD_VARS if os.environ.get(k)})
        log_path = work / "stdout.txt"
        t0 = time.monotonic()
        timed_out = False
        with open(log_path, "wb") as log:
            proc = subprocess.Popen(cmd, cwd=str(out_dir), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
            try:
                # the runner stops the step itself at timeout_s; this is for a step stuck in native code, plus the
                # interpreter's start, the imports and writing the results
                proc.wait(timeout=timeout_s + 10)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    proc.kill()
                proc.wait()
        wall = time.monotonic() - t0
        raw = log_path.read_bytes()[-4000:].decode(errors="replace")
        run = _read_manifest(out_dir, layers, imports, raw, timed_out, wall, timeout_s, proc.returncode)
        size, n_files = _dir_size(out_dir)
        if size > max_output_bytes or n_files > 2000:
            run.ok = False
            run.error = {"type": "OutputTooLarge", "message": f"the step wrote {size / 2 ** 20:.1f} MB in {n_files} files; "
                                                              f"the cap is {max_output_bytes / 2 ** 20:.0f} MB and 2000 files"}
            run.numbers, run.tables, run.figures, run.texts = [], [], [], []
            for p in list(out_dir.iterdir()):
                if p.name != ".runner":
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        return run
    finally:
        for root, dirs, files in os.walk(work):
            os.chmod(root, 0o755)
        shutil.rmtree(work, ignore_errors=True)
        for sub in (".mpl", ".tmp"):
            shutil.rmtree(out_dir / sub, ignore_errors=True)


def _read_manifest(out_dir, layers, imports, raw_out, timed_out, wall, timeout_s, rc):
    """The child's manifest, checked again here: nothing the sandboxed process wrote is taken on trust."""
    man_path = out_dir / ".runner" / "manifest.json"
    base = dict(out_dir=out_dir, layers=layers, imports=imports, timed_out=timed_out, wall_s=round(wall, 2))
    if timed_out:
        return SandboxRun(False, {"type": "Timeout", "message": f"the step did not finish within {timeout_s} s and was "
                                                                "stopped; make it faster or work on less data"},
                          stdout_tail=raw_out, **base)
    try:
        man = json.loads(man_path.read_text())
        if not isinstance(man, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as e:
        return SandboxRun(False, {"type": "Crashed", "message": f"the step's process ended (exit {rc}) without "
                                                                f"results ({type(e).__name__}); its output: "
                                                                f"{raw_out[-600:].strip() or 'none'}"},
                          stdout_tail=raw_out, **base)
    tail = str(man.get("stdout_tail") or "")[-6000:]
    if raw_out.strip():
        tail = (tail + "\n" + raw_out[-1500:]).strip()
    refusals = [r for r in (man.get("refusals") or []) if isinstance(r, dict)][:50]
    run = SandboxRun(bool(man.get("ok")), man.get("error") if isinstance(man.get("error"), dict) else None,
                     stdout_tail=tail, refusals=refusals, python=str(man.get("python") or ""), **base)
    if not run.ok:
        if run.error is None:
            run.error = {"type": "Error", "message": "the step failed"}
        run.error = {k: str(v)[:3000] if not isinstance(v, int) else v for k, v in run.error.items()}
        run.timed_out = run.error.get("type") == "TimeoutError"
        return run
    bad = []
    units = man.get("units") if isinstance(man.get("units"), dict) else {}
    for n in man.get("numbers") or []:
        k, v = (n or {}).get("key"), (n or {}).get("value")
        if not _check_key(k) or not (v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))):
            bad.append(f"number {k!r}")
            continue
        u = units.get(k)
        if u is None:
            u = units.get(k.split("/")[0], "")
        run.numbers.append({"key": k, "value": None if v is None or not math.isfinite(float(v)) else float(v),
                            "unit": str(u or "")[:40]})
    for t in man.get("texts") or []:
        k, v = (t or {}).get("key"), (t or {}).get("value")
        if not _check_key(k) or not isinstance(v, str):
            bad.append(f"text {k!r}")
            continue
        run.texts.append({"key": k, "value": v[:2000]})
    import pandas as pd
    for t in man.get("tables") or []:
        k, f = (t or {}).get("key"), (t or {}).get("file")
        p = out_dir / str(f or "")
        if not _check_key(k) or not f or not _inside(p, out_dir) or not p.is_file() or p.suffix != ".csv":
            bad.append(f"table {k!r}")
            continue
        try:
            df = pd.read_csv(p)
        except Exception:  # noqa: BLE001 - an empty table has no columns
            df = pd.DataFrame()
        run.tables.append({"key": k, "file": str(Path(f)), "rows": int(len(df)), "cols": int(df.shape[1]),
                           "columns": [str(c) for c in df.columns][:500]})
    for fg in man.get("figures") or []:
        k, f = (fg or {}).get("key"), (fg or {}).get("file")
        p = out_dir / str(f or "")
        if not _check_key(k) or not f or not _inside(p, out_dir) or not p.is_file() or \
                p.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
            bad.append(f"figure {k!r}")
            continue
        run.figures.append({"key": k, "file": str(Path(f))})
    keys = [x["key"] for x in run.numbers + run.texts + run.tables + run.figures]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        bad.append("the same key twice: " + ", ".join(dup[:5]))
    if bad:
        run.ok = False
        run.error = {"type": "ResultError", "message": "these results could not be checked: " + ", ".join(bad[:10])}
    return run


# ------------------------------------------------------------------ approvals of custom code on this machine
class Approvals:
    """Custom code approved on this machine for replay without the model, by sha256 (<home>/custom_approvals.json,
    next to the lab settings). An entry says which step, from which workflow, when and by whom."""

    def __init__(self, home):
        self.path = Path(home).expanduser() / APPROVALS_FILE

    def _read(self):
        try:
            d = json.loads(self.path.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def list(self):
        return self._read()

    def approved(self, sha):
        return str(sha) in self._read()

    def approve(self, sha, name="", workflow=None, code=None, who=None):
        if code is not None and sha256_text(code) != sha:
            raise CustomStepError("the code does not match its sha256")
        d = self._read()
        import getpass
        try:
            user = who or getpass.getuser()
        except Exception:  # noqa: BLE001
            user = who or "scientist"
        d[str(sha)] = {"name": name, "workflow": workflow, "approved_at": round(time.time(), 1), "by": user}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.tmp")
        tmp.write_text(json.dumps(d, indent=1))
        tmp.replace(self.path)
        return d[str(sha)]

    def revoke(self, sha):
        d = self._read()
        got = d.pop(str(sha), None)
        if got is not None:
            self.path.write_text(json.dumps(d, indent=1))
        return got is not None


# ------------------------------------------------------------------ the tool's logic, per analysis
@dataclass
class CustomState:
    approved: set = field(default_factory=set)       # code sha256 the scientist accepted in this analysis
    rejected: set = field(default_factory=set)       # step names the scientist rejected
    attempts: dict = field(default_factory=dict)     # step name -> runs so far


def state(ws):
    st = getattr(ws, "custom_state", None)
    if st is None:
        st = ws.custom_state = CustomState()
    return st


def mode_of(settings):
    m = str((settings or {}).get("agent.custom_steps") or DEFAULT_MODE)
    return m if m in MODES else DEFAULT_MODE


def timeout_of(settings):
    try:
        return int((settings or {}).get("agent.custom_step_timeout_s") or DEFAULT_TIMEOUT_S)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_S


def clean_name(name):
    from .artifacts import clean_id_part
    n = clean_id_part(str(name or "").strip().lower().replace(" ", "_"))[:40]
    if not n or n == "_":
        raise CustomStepError("give the step a short name, e.g. mito_stress")
    return n


def _table_file(store, aid):
    a = store.get(aid)
    if a is None or a.kind != "table" or not a.path:
        return None
    return store.run_dir / a.path


def resolve_inputs(ws, inputs):
    """[{name (as the code uses it), file, source, artifact?, path, sha256, bytes}] for a data file name, an output
    file this analysis wrote, or a stored table (its artifact ID, optionally as table:<id>), exported to CSV."""
    from .tools import ToolError
    if isinstance(inputs, str):
        inputs = [inputs]
    out = []
    for raw in list(inputs or [])[:MAX_INPUTS + 1]:
        s = str(raw).strip()
        if not s:
            continue
        aid = s[6:] if s.startswith("table:") else s
        if aid.endswith(".csv") and "__" in aid and _table_file(ws.store, aid[:-4].replace("__", "/")) is not None:
            aid = aid[:-4].replace("__", "/")          # a stored table by the file name the step reads it as
        tf = _table_file(ws.store, aid) if "/" in aid or s.startswith("table:") else None
        if tf is not None and tf.is_file():
            name = aid.replace("/", "__") + ".csv"
            out.append({"name": name, "source": "table", "artifact": aid, "path": tf})
            continue
        if s.startswith("table:"):
            raise ToolError(f"no stored table {aid!r}; list_artifacts shows the IDs of tables")
        try:
            p = ws.data_path(s)
            src = "data"
        except ToolError:
            p = ws.out_dir / Path(s).name
            if not (p.is_file() and Path(s).name in ws.outputs):
                raise ToolError(f"no input {s!r}: give data files by name ({', '.join(ws.file_names()[:12])}), "
                                "or stored tables by artifact ID (table:<id>; the code reads it as "
                                "read_table('table:<id>'))") from None
            src = "output"
        if p.is_dir():
            raise ToolError(f"{s} is a folder; name the files")
        out.append({"name": Path(s).name, "source": src, "path": p})
    if len(out) > MAX_INPUTS:
        raise ToolError(f"at most {MAX_INPUTS} inputs")
    names = [i["name"] for i in out]
    if len(set(names)) != len(names):
        raise ToolError(f"two inputs have the same file name: {names}")
    for i in out:
        i["sha256"] = sha256_file(i["path"])
        i["bytes"] = i["path"].stat().st_size
    return out


def _public_inputs(ins):
    return [{k: v for k, v in i.items() if k != "path"} for i in ins]


def _rel(ws_out, p):
    try:
        return str(Path(p).resolve().relative_to(Path(ws_out).resolve()))
    except ValueError:
        return str(p)


def dry_run_view(run_dir, run):
    """What the review card shows of a dry run: values, table previews, figures (paths relative to the run folder)."""
    import pandas as pd
    folder = _rel(run_dir, run.out_dir)
    tables = []
    for t in run.tables:
        try:
            df = pd.read_csv(run.out_dir / t["file"]).head(12)
            rows = json.loads(df.to_json(orient="records"))
        except Exception:  # noqa: BLE001
            rows = []
        tables.append({**t, "file": f"{folder}/{t['file']}", "preview": rows})
    return {"ok": run.ok, "error": run.error_text() or None, "numbers": run.numbers[:400],
            "more_numbers": max(0, len(run.numbers) - 400), "texts": run.texts[:40], "tables": tables,
            "figures": [{**f, "file": f"{folder}/{f['file']}"} for f in run.figures],
            "stdout_tail": run.stdout_tail[-3000:], "wall_s": run.wall_s,
            "refusals": run.refusals[:20], "layers": run.layers, "folder": folder}


def provenance(name, purpose, code, sha, ins, run, reviewed, folder):
    return {"tool": "custom_step", "custom": True, "validated": False, "step": name, "purpose": purpose,
            "code": code, "code_sha256": sha, "inputs": _public_inputs(ins), "packages": package_versions(),
            "python": run.python, "wall_s": run.wall_s, "stdout_tail": run.stdout_tail[-1500:],
            "sandbox": run.layers, "reviewed": reviewed, "folder": folder,
            **({"extensions": run.extensions} if getattr(run, "extensions", None) else {})}


def store_outputs(store, run_dir, name, prov, run):
    """The dry run's outputs as artifacts custom/<name>/<key> (a step run again replaces its earlier outputs).
    Returns {"numbers": [...], "texts": [...], "tables": [...], "figures": [...]} with the stored IDs."""
    from .artifacts import ID_RE, Artifact
    prefix = f"custom/{name}/"
    for aid in [a for a in store.items if a.startswith(prefix)]:
        old = store.items.pop(aid)
        if old.path and (Path(store.run_dir) / old.path).is_file() and \
                (Path(store.run_dir) / old.path).parent == store.dir:
            (Path(store.run_dir) / old.path).unlink(missing_ok=True)
    got = {"numbers": [], "texts": [], "tables": [], "figures": []}

    def put(a):
        if not ID_RE.match(a.id):
            raise CustomStepError(f"bad artifact id {a.id!r}")
        store.items[a.id] = a
        if hasattr(store, "_log"):         # the run's ledger (trace.py), as ArtifactStore._put does
            store._log(a)
    for n in run.numbers:
        aid = prefix + n["key"]
        put(Artifact(aid, "number", float("nan") if n["value"] is None else n["value"], n["unit"],
                     f"{n['key']} (custom step {name}, not validated)", "", prov))
        got["numbers"].append({"id": aid, "value": n["value"], "unit": n["unit"]})
    for t in run.texts:
        aid = prefix + t["key"]
        put(Artifact(aid, "text", t["value"], "", f"{t['key']} (custom step {name})", "", prov))
        got["texts"].append({"id": aid, "value": t["value"]})
    for kind, items, suffix in (("table", run.tables, ".csv"), ("figure", run.figures, ".png")):
        for t in items:
            aid = prefix + t["key"]
            dst = store.dir / (aid.replace("/", "__") + suffix)
            shutil.copyfile(run.out_dir / t["file"], dst)
            put(Artifact(aid, kind, None, "", f"{t['key']} (custom step {name}, not validated)",
                         str(dst.relative_to(store.run_dir)), prov))
            got[kind + "s"].append({"id": aid, **({"rows": t["rows"], "columns": t["columns"]} if kind == "table" else
                                                  {"path": str(dst.relative_to(store.run_dir))})})
    store.save()
    return got


def compact_values(numbers, name, limit=600):
    """The stored numbers as the model reads them, short enough for a tool result: {key: value} and, for one value per
    sample or well, {key: {sample: value}}; units once per key. Returns (values, units, how many shown)."""
    prefix = f"custom/{name}/"
    values, units, shown = {}, {}, 0
    for n in numbers:
        if shown >= limit:
            break
        key = n["id"][len(prefix):]
        v = n["value"] if n["value"] is None else float(f"{n['value']:.6g}")
        head, _, last = key.rpartition("/")
        if head:
            values.setdefault(head, {})[last] = v
        else:
            values[key] = v
        if n.get("unit"):
            units.setdefault(head or key, n["unit"])
        shown += 1
    return values, units, shown


def recipe_entry(name, purpose, code, sha, ins, outputs, reviewed, run):
    """A custom step as the recipe and a saved workflow keep it. The "custom" object (code and sha256) marks it, so an
    importer can flag custom code without knowing anything else about the step."""
    return {"op": "custom_step", "name": name, "purpose": purpose,
            "inputs": [{"name": i["name"], "source": i["source"], **({"artifact": i["artifact"]} if i.get("artifact")
                                                                     else {}), "sha256": i["sha256"]} for i in ins],
            "custom": {"code": code, "sha256": sha},   # exactly this shape: sha256 = hex sha256 of the code's UTF-8
            "runner": 1, "validated": False,
            "outputs": [x["id"] for k in ("numbers", "texts", "tables", "figures") for x in outputs[k]],
            "reviewed": reviewed, "packages": package_versions(), "wall_s": run.wall_s,
            **({"extensions": run.extensions} if getattr(run, "extensions", None) else {})}


def _record(ws, entry):
    steps = [s for s in ws.custom_steps if s.get("name") != entry["name"]]
    ws.custom_steps[:] = steps + [entry]
    ws.save_state()


def _log(ws, **fields):
    if getattr(ws, "event_log", None):
        try:
            ws.event_log("custom_step", **fields)
        except Exception:  # noqa: BLE001 - the experiment log must not stop the analysis
            pass


def review_request(ws, name, purpose, code, sha, ins, run, imports):
    return {"kind": "custom_step", "title": f"Check the custom step “{name}”", "name": name, "purpose": purpose,
            "code": code, "sha256": sha, "imports": imports, "inputs": _public_inputs(ins),
            "dry_run": dry_run_view(ws.out_dir, run),
            "help": "The agent wrote this code because no built-in tool covers it. It ran once in the sandbox (no "
                    "network, no other programs, no writes outside its folder); nothing is stored yet. Accept stores "
                    "its outputs as results of this analysis, marked not validated. Revise sends your words back to "
                    "the agent, which changes the code and shows it to you again. Reject: the step is not used."}


# who wrote a step's code, when it was not the agent alone: the scientist's own step in an analysis built by hand
# (manual.py), code the scientist edited in a new version (tools_custom.custom_code_hook), or the AI's step the
# scientist confirmed. Such a step needs no review card: the scientist wrote or read it before it ran.
REVIEWED_BY = {"scientist": "written by the scientist", "edited": "edited by the scientist",
               "ai_confirmed": "written by the AI, confirmed by the scientist"}


def author_of(ws, name):
    """"edited" (this replay changes the step's code at the scientist's word), else the actor of the step being run
    (manual.py and revise.py set ws.current_actor around each call), when it is one of REVIEWED_BY's."""
    if name in (getattr(ws, "custom_authors", None) or {}):
        return "edited"
    who = getattr(ws, "current_actor", None)
    return who if who in REVIEWED_BY else None


def run_step(ws, name, purpose, code, inputs):
    """The custom_step tool (tools_custom.py): policy, sandbox, review, storage. The lab's agent.custom_steps setting
    governs the agent's code; a step the scientist wrote or edited runs whatever it says (their own code)."""
    from .findings import Finding
    from .tools import ToolError
    settings = getattr(ws, "settings", None) or {}
    mode = mode_of(settings)
    st = state(ws)
    try:
        name = clean_name(name)
    except CustomStepError as e:
        raise ToolError(str(e)) from None
    author = author_of(ws, name)
    if mode == "off" and author is None:
        raise ToolError(OFF_TEXT)
    if name in st.rejected:
        raise ToolError(f"the scientist rejected the custom step {name!r}: do not run it again; continue with the "
                        "built-in tools and say in the report that this step was rejected")
    purpose = str(purpose or "").strip()
    if not purpose:
        raise ToolError("say in purpose what the step computes and why no built-in tool covers it")
    code = str(code or "")
    if not code.strip():
        raise ToolError("code is empty: give the body of a Python function that fills results")
    if len(code) > MAX_CODE_CHARS:
        raise ToolError(f"the code is {len(code)} characters; keep a custom step under {MAX_CODE_CHARS}")
    ins = resolve_inputs(ws, inputs)
    sha = sha256_text(code)
    st.attempts[name] = st.attempts.get(name, 0) + 1
    out = ws.out_dir / "custom" / name / f"{st.attempts[name]:02d}"
    if out.exists():
        shutil.rmtree(out)
    from . import extensions as X
    ext = X.for_workspace(ws)
    try:
        run = run_in_sandbox(code, {i["name"]: i["path"] for i in ins}, out, timeout_s=timeout_of(settings),
                             extensions=ext)
    except CustomStepError as e:
        raise ToolError(str(e)) from None
    run.extensions = {"approved": X.approved(ws), "dists": ext["pins"], "sha256": ext["sha"]} if ext else None
    folder = _rel(ws.out_dir, out)
    (out / "step.json").write_text(json.dumps({"name": name, "purpose": purpose, "code": code, "sha256": sha,
                                               "inputs": _public_inputs(ins), "ok": run.ok, "error": run.error,
                                               "refusals": run.refusals, "wall_s": run.wall_s, "layers": run.layers,
                                               "packages": package_versions(), "imports": run.imports},
                                              indent=1, default=str))
    if not run.ok:
        _log(ws, name=name, sha256=sha, decision="failed", error=run.error_text()[:300])
        raise ToolError(f"custom step {name} failed in the sandbox, nothing was stored: {run.error_text()}. Fix the "
                        "code and call custom_step again (same name).")
    interactive = getattr(ws, "review_handler", None) is not None and getattr(ws, "interactive", False)
    if author is not None:
        reviewed = REVIEWED_BY[author]
    elif mode == "ask" and interactive and sha not in st.approved:
        from .tools_review import _ask
        request, response = _ask(ws, review_request(ws, name, purpose, code, sha, ins, run, run.imports))
        if response is None:
            reviewed = "not reviewed (nobody answered)"
        elif response["decision"] == "approve":
            reviewed = "accepted by the scientist"
            st.approved.add(sha)
        elif response["decision"] == "adjust":
            words = str(response.get("revise") or response.get("comment") or "").strip()
            _log(ws, name=name, sha256=sha, decision="revise", comment=words)
            return {"stored": False, "step": name, "decision": "revise", "scientist_says": words or "(no text)",
                    "instruction": "Nothing was stored. Change the code as the scientist asks and call custom_step "
                                   "again with the same name; the new code is shown to them before it is used."}
        else:
            st.rejected.add(name)
            words = str(response.get("comment") or "").strip()
            _log(ws, name=name, sha256=sha, decision="reject", comment=words)
            return {"stored": False, "step": name, "decision": "reject", "comment": words,
                    "instruction": "The scientist rejected this custom step: nothing was stored. Do not use it or its "
                                   "values; continue with the built-in tools and say in the report that the step was "
                                   "rejected."}
    elif mode == "ask" and interactive:
        reviewed = "accepted earlier in this analysis (the same code)"
    elif mode == "ask":
        reviewed = "not reviewed (batch run)"
    else:
        reviewed = "not reviewed (custom steps run without review in this lab's settings)"
    prov = provenance(name, purpose, code, sha, ins, run, reviewed, folder)
    got = store_outputs(ws.store, ws.out_dir, name, prov, run)
    _record(ws, recipe_entry(name, purpose, code, sha, ins, got, reviewed, run))
    found = [f.to_dict() | {"key": ws.findings.key(f)}
             for f in integrity_findings(ws, name, code, ins, run, timeout_of(settings), ext, out)]
    if mode == "ask" and reviewed.startswith("not reviewed"):
        f = Finding("custom.unreviewed", "warn",
                    f"The custom step {name} ran without the scientist reviewing its code ({reviewed.split('(')[1][:-1]}"
                    "). Its values are reported as not reviewed; check the code (in the step's provenance) before "
                    "relying on them.", [name], {"code_sha256": sha})
        ws.findings.add(f)
        found.append(f.to_dict() | {"key": ws.findings.key(f)})
    _log(ws, name=name, sha256=sha, decision="stored", reviewed=reviewed,
         outputs=len(got["numbers"]) + len(got["tables"]) + len(got["figures"]) + len(got["texts"]))
    values, units, shown = compact_values(got["numbers"], name)
    res = {"stored": True, "step": name, "reviewed": reviewed,
           "cite_as": f"[[custom/{name}/<key>]], or [[custom/{name}/<key>/<sample>]] for one value per sample (as "
                      f"value_id in compare_groups: custom/{name}/<key>/{{sample}})",
           "texts": got["texts"][:20], "tables": got["tables"], "figures": [f["id"] for f in got["figures"]],
           "units": units, "values": values,
           **({"values_not_shown": len(got["numbers"]) - shown} if shown < len(got["numbers"]) else {}),
           "wall_s": run.wall_s, "note": NOT_VALIDATED}
    if run.stdout_tail.strip():
        res["printed"] = run.stdout_tail[-800:]
    lib_ref = [r["message"] for r in run.refusals if r.get("origin") != "step"]
    if lib_ref:
        res["sandbox_notes"] = sorted(set(lib_ref))[:5]
    if found:
        res["findings"] = found
    return res


INTEGRITY_CODES = ("custom.hardcoded_values", "custom.output_independent_of_inputs",
                   "custom.input_values_overwritten", "custom.simulated_data")


def integrity_findings(ws, name, code, ins, run, timeout_s, extensions, out):
    """custom_lint's checks on a stored step: numbers typed into the code that reach results (static), and numbers
    that stay the same when the measured input values are perturbed (a second sandbox run). Adds the findings to the
    log (an earlier one of this step that the new code no longer raises is dropped) and returns them."""
    from . import custom_lint
    now = [custom_lint.hardcoded_finding(name, code)]
    check = custom_lint.input_dependence(code, ins, run, Path(out).parent / f"{Path(out).name}-perturbed",
                                         run_in_sandbox, min(timeout_s, max(15, run.wall_s * 3 + 5)),
                                         extensions=extensions, seed=int(sha256_text(code)[:8], 16))
    now.append(custom_lint.independence_finding(name, check))
    from .integrity_checks import custom_code_findings     # typed values written into the data; random draws
    now += custom_code_findings(name, code)
    now = [f for f in now if f is not None]
    keys = {ws.findings.key(f) for f in now}
    for f in list(ws.findings.items):
        if f.code in INTEGRITY_CODES and list(f.samples) == [name] and ws.findings.key(f) not in keys:
            ws.findings.items.remove(f)
            ws.findings.acknowledged.pop(ws.findings.key(f), None)
    for f in now:
        ws.findings.add(f)
    return now


def input_choices(ws):
    """What a step can read, for the scientist's editor: [{value, label}] for each data file, each file this analysis
    wrote and each stored table (as table:<id>)."""
    out = [{"value": n, "label": f"{n} (data file)"} for n in ws.file_names()]
    out += [{"value": n, "label": f"{n} (written by this analysis)"} for n in getattr(ws, "outputs", []) or []]
    for aid, a in sorted((getattr(ws.store, "items", None) or {}).items()):
        if a.kind == "table" and not str(aid).startswith("custom/"):
            out.append({"value": f"table:{aid}", "label": f"{aid} (stored table)"})
    return out


def try_code(ws, name, code, inputs, timeout_s=None):
    """Run code once in the sandbox and store nothing: the scientist's dry run of a step they write or edit. The
    figures and tables go to <out>/custom/<name>/dry-run (replaced by the next try). Raises CustomStepError."""
    from .tools import ToolError
    name = clean_name(name)
    code = str(code or "")
    if not code.strip():
        raise CustomStepError("the code is empty: fill results, e.g. results['mean'] = float(df['value'].mean())")
    if len(code) > MAX_CODE_CHARS:
        raise CustomStepError(f"the code is {len(code)} characters; keep a custom step under {MAX_CODE_CHARS}")
    try:
        ins = resolve_inputs(ws, inputs)
    except ToolError as e:
        raise CustomStepError(str(e)) from None
    out = Path(ws.out_dir) / "custom" / name / "dry-run"
    if out.exists():
        shutil.rmtree(out)
    from . import extensions as X
    ext = X.for_workspace(ws)
    run = run_in_sandbox(code, {i["name"]: i["path"] for i in ins}, out,
                         timeout_s=timeout_s or timeout_of(getattr(ws, "settings", None)), extensions=ext)
    return {"name": name, "sha256": sha256_text(code), "inputs": _public_inputs(ins), "imports": run.imports,
            "dry_run": dry_run_view(ws.out_dir, run)}


# ------------------------------------------------------------------ verifier, report
def verify_hook(ws):
    """custom.not_validated (info, must be acknowledged) while the analysis has stored custom-step results."""
    from .findings import Finding
    steps = [s for s in (getattr(ws, "custom_steps", None) or []) if s.get("outputs")]
    if not steps:
        return []
    names = sorted(s["name"] for s in steps)
    return [Finding("custom.not_validated", "info",
                    f"Results of the custom step{'s' if len(names) > 1 else ''} {', '.join(names)} come from code "
                    "written during this analysis, not from a validated BioAnalyst tool. They can be replayed "
                    "(code, inputs and package versions are stored) but were not validated; say so in the report "
                    "wherever they are used.", names,
                    {"code_sha256": {s["name"]: s["custom"]["sha256"] for s in steps}})]


def is_custom(aid):
    return str(aid).startswith("custom/")


def report_section(ws, cited):
    """The 'Custom steps (not validated)' section of a report that cites custom artifacts."""
    cited = sorted(set(cited))
    by_step = {}
    for aid in cited:
        parts = aid.split("/")
        if len(parts) >= 3:
            by_step.setdefault(parts[1], []).append(aid)
    steps = {s["name"]: s for s in getattr(ws, "custom_steps", None) or []}
    ack = None
    for f in ws.findings.items:
        if f.code == "custom.not_validated":
            ack = ws.findings.acknowledged.get(ws.findings.key(f))
    lines = ["## Custom steps (not validated)", "",
             "Values marked † come from code written during this analysis for data no built-in tool covers. The code "
             "ran in a sandbox (no network, no other programs, no writes outside its folder) and can be replayed "
             "(reproduce.py), but it is not a validated BioAnalyst method: check it before relying on these values.",
             ""]
    for name, ids in by_step.items():
        s = steps.get(name) or {}
        sha = (s.get("custom") or {}).get("sha256", "")
        ins = ", ".join(f"`{i['name']}`" for i in s.get("inputs") or []) or "none"
        purpose = re.split(r"\s\(|:\s|\.\s", s.get("purpose") or "custom step", maxsplit=1)[0].rstrip(".")
        fams = {}                       # cited values by key, e.g. mean_basal (3 values)
        for aid in ids:
            key = aid.split("/")[2]
            fams[key] = fams.get(key, 0) + 1
        lines.append(f"- **{name}** ({s.get('reviewed') or 'review not recorded'}): {purpose}. Input {ins}; code "
                     f"sha256 `{sha[:16]}`. Cited: " + ", ".join(f"{k}" + (f" ({n} values)" if n > 1 else "")
                                                              for k, n in fams.items()) + ".")
    lines.append("")
    lines.append("*Acknowledged:* " + (ack if ack else "not acknowledged by the agent") + "")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ replay (reproduce.py, workflows)
def replay_steps(steps, data_dir, store, *, approved=None, timeout_s=DEFAULT_TIMEOUT_S, reviewed="replayed"):
    """Re-run recorded custom steps in the sandbox, in order, on `data_dir` (data inputs by name) and `store` (table
    inputs by artifact ID, e.g. from the replayed assays). Each step's code must match its recorded sha256; with
    `approved` (a set of sha256), code not in it is not run. Returns [{name, ok, error, ids}]."""
    data_dir = Path(data_dir)
    run_dir = Path(store.run_dir)
    out = []
    for s in steps or []:
        name = clean_name(s.get("name"))
        c = s.get("custom") or {}
        code, sha = c.get("code") or "", c.get("sha256") or ""
        if sha256_text(code) != sha:
            out.append({"name": name, "ok": False, "error": "the code does not match its recorded sha256", "ids": []})
            continue
        if approved is not None and sha not in approved:
            out.append({"name": name, "ok": False, "error": "this code is not approved on this machine", "ids": []})
            continue
        ins, missing = [], []
        for i in s.get("inputs") or []:
            if i.get("source") == "table" and i.get("artifact"):
                p = _table_file(store, i["artifact"])
            else:
                p = data_dir / i["name"]
                if not p.is_file():
                    same = [q for q in sorted(data_dir.iterdir()) if q.is_file() and q.suffix == Path(i["name"]).suffix
                            and not q.name.startswith(".")] if data_dir.is_dir() else []
                    p = same[0] if len(same) == 1 else p
            if p is None or not Path(p).is_file():
                missing.append(i["name"])
                continue
            ins.append({"name": i["name"], "source": i.get("source", "data"), "path": Path(p),
                        **({"artifact": i["artifact"]} if i.get("artifact") else {}),
                        "sha256": sha256_file(p), "bytes": Path(p).stat().st_size})
        if missing:
            out.append({"name": name, "ok": False, "error": f"inputs not found: {', '.join(missing)}", "ids": []})
            continue
        folder = run_dir / "custom" / name / "replay"
        if folder.exists():
            shutil.rmtree(folder)
        ext = None
        if (s.get("extensions") or {}).get("approved"):     # the approved extra packages, rebuilt from the exact pins
            from . import extensions as X
            try:
                got_x = X.ensure([{"name": e["name"], "version": e["version"]} for e in s["extensions"]["approved"]],
                                 approved=s["extensions"]["approved"])
            except Exception as e:  # noqa: BLE001 - said per step: the replay goes on without this one
                out.append({"name": name, "ok": False, "error": f"its extra packages could not be rebuilt: {e}",
                            "ids": []})
                continue
            ext = {"paths": [got_x["site"]], "modules": got_x["modules"], "pins": got_x["dists"], "sha": got_x["sha"]}
        run = run_in_sandbox(code, {i["name"]: i["path"] for i in ins}, folder, timeout_s=timeout_s, extensions=ext)
        run.extensions = s.get("extensions") if ext else None
        if not run.ok:
            out.append({"name": name, "ok": False, "error": run.error_text(), "ids": []})
            continue
        prov = provenance(name, s.get("purpose") or "", code, sha, ins, run, reviewed, _rel(run_dir, folder))
        got = store_outputs(store, run_dir, name, prov, run)
        entry = recipe_entry(name, s.get("purpose") or "", code, sha, ins, got, reviewed, run)
        out.append({"name": name, "ok": True, "error": None, "entry": entry,
                    "ids": [x["id"] for k in ("numbers", "texts", "tables", "figures") for x in got[k]]})
    return out


def workflow_steps(wf):
    """The custom steps a saved workflow carries (in its recipe), in order."""
    return [s for s in ((wf or {}).get("recipe") or {}).get("custom_steps") or []
            if isinstance(s, dict) and isinstance(s.get("custom"), dict)]


def unapproved(wf, approvals):
    """The workflow's custom steps whose code is not approved on this machine: [{name, purpose, sha256, code}]."""
    return [{"name": s.get("name"), "purpose": s.get("purpose"), "sha256": s["custom"].get("sha256"),
             "code": s["custom"].get("code"), "inputs": [i.get("name") for i in s.get("inputs") or []]}
            for s in workflow_steps(wf) if not approvals.approved(s["custom"].get("sha256"))]


def guided_text(wf):
    """For a guided run of a workflow with custom steps: their code as the starting point."""
    steps = workflow_steps(wf)
    if not steps:
        return ""
    parts = ["\nThe workflow has custom steps (code written in the analysis it was saved from, not validated). Use the "
             "built-in tools for everything they cover. For what no tool covers, start from this code with "
             "custom_step (same name and inputs as far as this data has them); change only what this data needs, and "
             "the scientist reviews it before it is used:"]
    for s in steps:
        ins = [i.get("name") for i in s.get("inputs") or []]
        parts.append(f"\ncustom_step name={s.get('name')!r}, inputs={ins}, purpose: {s.get('purpose') or ''}\n"
                     f"```python\n{s['custom'].get('code', '').rstrip()}\n```")
    return "\n".join(parts) + "\n"


def replay_into(ws, steps, approved, timeout_s=DEFAULT_TIMEOUT_S):
    """Replay a workflow's custom steps into an open workspace (after its assays): their outputs are stored and the
    steps recorded in the recipe. Only code in `approved` runs. Returns [errors]."""
    errors = []
    for r in replay_steps(steps, ws.data_dir, ws.store, approved=approved, timeout_s=timeout_s,
                          reviewed="approved on this machine for replay"):
        if r["ok"]:
            _record(ws, r["entry"])
        else:
            errors.append(f"custom step {r['name']}: {r['error']}")
    return errors


def replay_workflow(wf, data_dir, out_dir, approvals, event_log=None, allow_env_change=False):
    """Apply a workflow's custom steps to new data without the model (a workflow with no flow steps; flow workflows
    replay their gates first, workflows.replay_flow). Every custom step's code must be approved on this machine, and the
    environment is checked against the analysis the workflow was saved from (environment.guard_workflow)."""
    from . import environment as env_mod
    from . import methods as methods_mod
    from . import report as report_mod
    from . import tools as T
    from . import verifier
    t0 = time.time()
    steps = workflow_steps(wf)
    if not steps:
        raise CustomStepError("this workflow has no custom steps to replay")
    todo = unapproved(wf, approvals)
    if todo:
        raise CustomStepError("custom code not approved on this machine: " + ", ".join(s["name"] for s in todo))
    env_check = env_mod.guard_workflow(wf, allow=allow_env_change)
    ws = T.Workspace(data_dir, out_dir)
    ws.sheet_text = wf.get("sheet_template", "")
    approved = {s["custom"]["sha256"] for s in steps}
    errors = replay_into(ws, steps, approved)
    verifier.verify(ws)
    ws.save_state()
    lines = [f"# {wf['name']}: applied without the model", "",
             f"The saved workflow \"{wf['name']}\" was applied to the files in this folder by replaying its custom "
             f"step{'s' if len(steps) > 1 else ''} ({', '.join(s['name'] for s in steps)}) with the recorded code, "
             "approved on this machine.", ""]
    nums = [a for a in ws.store.items.values() if is_custom(a.id) and a.kind == "number"]
    if nums:
        lines += ["## Results", "", "| value | stored as |", "| --- | --- |"]
        from .artifacts import fmt_number
        for a in nums[:200]:
            lines.append(f"| {fmt_number(a.value, a.unit)} † | `{a.id}` |")
        lines.append("")
    if errors:
        lines += ["## Steps that could not be applied", ""] + [f"- {e}" for e in errors] + [""]
    lines.append(report_mod.findings_section(ws))
    lines.append(report_section(ws, [a.id for a in nums]))
    (ws.out_dir / "report.md").write_text("\n".join(lines))
    T.export_reproduction(ws)
    meta = {"reason": "finished" if not errors else "finished with errors", "finished": True, "mode": "replay",
            "workflow": wf.get("slug"), "model": None, "wall_s": round(time.time() - t0, 1), "outputs": ws.outputs,
            "data_dir": str(ws.data_dir), "errors": errors, "settings": wf.get("settings") or {}}
    meta["environment"] = env_mod.write_run_record(ws, replay=env_mod.replay_block(
        f"workflow {wf.get('slug')}", env_check["recorded"], env_check))
    (ws.out_dir / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
    methods_mod.write_methods(ws.out_dir)
    if event_log:
        event_log("workflow_applied", name=wf["name"], mode="replay", errors=errors or None)
    return meta
