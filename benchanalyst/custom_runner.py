"""The runner of a custom analysis step, in its own process. custom_step.py starts it; nothing imports it.

    <the run's venv python> -I -B custom_runner.py SPEC.json        (cwd: the step's fresh output folder)

It is self-contained (the standard library and the allowed analysis packages only), because with -I the
BenchAnalyst package is not on the path and the runner file is copied next to the spec before it starts.

What it does, in order:
1. reads the spec (the code, the read-only folder of inputs, the output folder, the allowed folders, limits);
2. sets resource limits: no file larger than the output cap (RLIMIT_FSIZE), no core files, a CPU-time backstop;
3. imports numpy, pandas, matplotlib (Agg) and scipy before the audit hook, so their native libraries load first;
4. installs a sys.addaudithook hook (it cannot be removed) that refuses
   - network: socket creation, connect, bind, name lookups; urllib/http/ftp/smtp requests;
   - process control: subprocess, os.system, os.exec*, os.posix_spawn, os.spawn*, fork, kill;
   - native code: ctypes from the step's own code, loading a native library from outside the Python install,
     sqlite extensions, and importing cffi or psutil;
   - file access: writes outside the output folder (and any symlink or hard link), reads and directory listings
     outside the input copy, the output folder and the Python and site-packages trees;
   - tracing the interpreter (sys.settrace/setprofile, gc.get_objects/get_referrers), changing resource limits;
5. runs the step's code as the body of a function, with inputs, read_table, results and units, and np, pd, plt,
   scipy and stats already imported;
6. writes what the code put in `results` (numbers, small tables, figures, short texts) to the output folder and a
   manifest (.runner/manifest.json) that the parent checks again before anything is stored.

A refusal raises a PermissionError (an ImportError for imports) with a sentence that says what was refused, and is
listed in the manifest even when the code caught it. The hook is a tripwire for ordinary code, not a security
boundary against code written to defeat it (custom_step.py says what the kernel sandbox adds on macOS).
"""

import ast
import io
import json
import os
import sys
import time
import traceback

RUNNER_VERSION = 1
USER_FILE = "<custom step>"
KEY_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.+-")
MAX_TEXT = 2000
MAX_TABLE_ROWS = 100_000
MAX_TABLE_COLS = 500
MAX_NUMBERS = 5000
TAIL_CHARS = 6000

NET_EVENTS = ("urllib.Request", "http.client.connect", "http.client.send", "ftplib.connect", "ftplib.sendcmd",
              "smtplib.connect", "smtplib.send", "poplib.connect", "poplib.putline", "imaplib.open", "imaplib.send",
              "nntplib.connect", "nntplib.putline", "telnetlib.Telnet.open", "telnetlib.Telnet.write",
              "webbrowser.open", "ssl.wrap_socket")
PROC_EVENTS = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty",
               "os.startfile", "os.kill", "os.killpg", "signal.pthread_kill", "pty.spawn")
TRACE_EVENTS = ("sys.settrace", "sys.setprofile", "sys.monitoring.register_callback", "gc.get_objects",
                "gc.get_referrers", "gc.get_referents", "sys.remote_exec", "cpython.remote_debugger_script",
                "resource.setrlimit", "resource.prlimit", "syslog.openlog", "syslog.syslog",
                "sqlite3.enable_load_extension", "sqlite3.load_extension")
WRITE_ONE = ("os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.chown", "os.chflags", "os.lchflags", "os.utime",
             "os.truncate", "os.mkfifo", "os.mknod", "os.setxattr", "os.removexattr", "shutil.rmtree",
             "shutil.chown", "tempfile.mkstemp", "tempfile.mkdtemp")
READ_ONE = ("os.listdir", "os.scandir", "os.getxattr", "os.listxattr")
COPY_EVENTS = ("shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree", "shutil.move")
# modules nobody in the sandbox may import (their importers treat them as optional): reading other processes
# (psutil reads the environment of other processes of the same user), foreign-function interfaces, HTTP clients
DENY_IMPORT_ALL = frozenset({"psutil", "cffi", "_cffi_backend", "requests", "urllib3", "httpx", "aiohttp",
                             "websocket", "websockets", "paramiko", "pexpect", "ptyprocess", "pycurl", "_tkinter"})
# modules the step's own code may not import (allowed packages import some of these themselves)
DENY_IMPORT_STEP = frozenset({"socket", "_socket", "ssl", "_ssl", "subprocess", "_posixsubprocess",
                              "multiprocessing", "_multiprocessing", "ctypes", "_ctypes", "urllib.request",
                              "urllib.response", "http", "http.client", "http.server", "http.cookiejar", "ftplib",
                              "smtplib", "poplib", "imaplib", "nntplib", "telnetlib", "socketserver", "xmlrpc",
                              "xmlrpc.client", "xmlrpc.server", "webbrowser", "asyncio", "pty",
                              "concurrent.futures.process", "dbm", "shelve"})
# harmless system files the allowed packages read (time zones, the OS version, CPU limits of a container)
READ_SYSTEM = ("/dev/null", "/dev/urandom", "/dev/random", "/usr/share/zoneinfo", "/private/var/db/timezone",
               "/etc/localtime", "/private/etc/localtime", "/System/Library/CoreServices/SystemVersion.plist",
               "/sys/fs/cgroup", "/proc/self/cgroup", "/proc/self/mountinfo",
               # Linux: the process's own map of loaded libraries (threadpoolctl finds the BLAS and OpenMP it limits
               # there, for scikit-learn) and the CPU count
               "/proc/self/maps", "/proc/self/status", "/proc/cpuinfo", "/sys/devices/system/cpu")


class SandboxRefusal(PermissionError):
    """An operation the custom-step sandbox does not allow."""


class SandboxImportRefusal(ImportError):
    """A module the custom-step sandbox does not allow."""


class TailBuffer(io.TextIOBase):
    """stdout/stderr of the step: the last TAIL_CHARS characters are kept, the rest only counted."""

    def __init__(self):
        self.buf, self.total = "", 0

    def writable(self):
        return True

    def write(self, s):
        s = str(s)
        self.total += len(s)
        self.buf = (self.buf + s)[-TAIL_CHARS:]
        return len(s)

    def flush(self):
        pass


def _norm_roots(paths):
    out = []
    for p in paths:
        if not p:
            continue
        for q in (os.path.normpath(os.path.abspath(p)), os.path.realpath(p)):
            q = q.rstrip("/") or "/"
            if q not in out:
                out.append(q)
    return tuple(out)


def install_hook(read_roots, write_roots, native_roots, skip_frames, refusals):
    """Install the audit hook. Every name it uses is bound here as a default argument (immutable values and functions
    taken now), so the step's code cannot change what the hook checks by rebinding module attributes later."""
    import posixpath

    def _hook(event, args, *, _read=tuple(read_roots), _write=tuple(write_roots), _native=tuple(native_roots),
              _skip=tuple(skip_frames), _log=refusals.append, _fspath=os.fspath, _fsdecode=os.fsdecode,
              _getcwd=os.getcwd, _norm=posixpath.normpath, _join=posixpath.join, _real=posixpath.realpath,
              _isinstance=isinstance, _str=str, _bytes=bytes, _int=int, _len=len, _getframe=sys._getframe,
              _Refusal=SandboxRefusal, _ImportRefusal=SandboxImportRefusal, _user=USER_FILE,
              _net=NET_EVENTS, _proc=PROC_EVENTS, _trace=TRACE_EVENTS, _w1=WRITE_ONE, _r1=READ_ONE,
              _copy=COPY_EVENTS, _deny_all=DENY_IMPORT_ALL, _deny_step=DENY_IMPORT_STEP, _exists=os.path.exists,
              _wflags=os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC, _tuple=tuple, _any=any):
        # the frequent, harmless events first (the hook runs on every one of them)
        if event in ("object.__getattr__", "sys._getframe", "sys._getframemodulename", "compile", "exec",
                     "marshal.loads", "marshal.dumps", "builtins.id", "object.__setattr__", "object.__delattr__",
                     "code.__new__", "function.__new__", "os.putenv", "os.unsetenv", "time.sleep"):
            return

        def path_of(p):
            if p is None:
                p = "."
            if _isinstance(p, _int):
                return None                     # an open file descriptor: it was checked when it was opened
            try:
                p = _fspath(p)
            except TypeError:
                return None
            if _isinstance(p, _bytes):
                p = _fsdecode(p)
            if not _isinstance(p, _str):
                return None
            if not p.startswith("/"):
                p = _join(_getcwd(), p)
            return _norm(p)

        def inside(p, roots):
            for r in roots:
                if p == r or p.startswith(r + "/"):
                    return True
            return False

        def allowed(p, roots):
            if inside(p, roots):
                return True
            try:
                return inside(_real(p), roots)
            except Exception:  # noqa: BLE001
                return False

        def origin():
            """'step' when the nearest frame outside this runner and the standard library (socket.create_connection,
            ctypes, importlib) is the step's own code, else 'lib' (an installed package doing its own work)."""
            try:
                f = _getframe(1)
            except ValueError:
                return "lib"
            n = 0
            while f is not None and n < 80:
                fn = f.f_code.co_filename
                if fn == _user:
                    return "step"
                if not (fn.startswith("<frozen") or (_any(fn.startswith(s) for s in _skip)
                                                     and "site-packages" not in fn)):
                    return "lib"
                f = f.f_back
                n += 1
            return "lib"

        def refuse(kind, text, exc=None):
            who = origin()
            _log({"kind": kind, "event": event, "message": text, "origin": who})
            raise (exc or _Refusal)("custom step sandbox: " + text)

        def check_write(p, what="writing"):
            q = path_of(p)
            if q is not None and not allowed(q, _write):
                refuse("write", f"{what} outside the step's output folder is not allowed ({q})")

        def check_read(p, what="reading"):
            q = path_of(p)
            if q is not None and not (allowed(q, _read) or allowed(q, _write)):
                refuse("read", f"{what} files outside the step's inputs and the Python installation is not allowed "
                               f"({q})")

        if event == "open":
            path, mode, flags = (_tuple(args) + (None, None, None))[:3]
            writing = (_isinstance(mode, _str) and any(c in mode for c in "wax+")) or \
                (mode is None and _isinstance(flags, _int) and flags & _wflags)
            if writing:
                check_write(path)
            else:
                check_read(path)
            return
        if event == "import":
            module, filename = args[0], args[1]
            top = _str(module).split(".")[0]
            if top in _deny_all or module in _deny_all:
                refuse("native" if top in ("cffi", "_cffi_backend", "psutil") else "network",
                       f"the module {module} is not available in custom steps", _ImportRefusal)
            if filename is not None:              # a native extension module is being loaded
                q = path_of(filename)
                if q is None or not allowed(q, _native):
                    refuse("native", f"loading native code from outside the Python installation is not allowed "
                                     f"({filename})", _ImportRefusal)
            if (module in _deny_step or top in _deny_step) and origin() == "step":
                refuse("import", f"custom steps may not import {module} (no network, other programs, native code "
                                 "or interpreter internals); use numpy, pandas, scipy, statsmodels, scikit-learn, "
                                 "scikit-image and matplotlib", _ImportRefusal)
            return
        if event.startswith("socket.") or event in _net:
            refuse("network", f"network access is not allowed ({event})")
        if event in _proc:
            detail = _str(args[0])[:80] if _len(args) else ""
            refuse("process", f"starting or signalling other programs is not allowed ({event} {detail})".rstrip())
        if event.startswith("ctypes."):
            if origin() == "step":
                refuse("native", f"native code through ctypes is not allowed ({event})")
            if event == "ctypes.dlopen" and args and args[0] is not None:
                name = _fsdecode(args[0]) if _isinstance(args[0], _bytes) else _str(args[0])
                # a path must be in the system or Python trees; a bare name must not be a file in the working
                # folder (dyld looks there for bare names)
                if ("/" in name and not allowed(path_of(name) or "", _native)) or \
                        ("/" not in name and _exists(_join(_getcwd(), name))):
                    refuse("native", f"loading a native library from outside the system and Python is not allowed "
                                     f"({name})")
            return
        if event in _trace:
            refuse("trace", f"{event} is not allowed in custom steps")
        if event in _w1:
            check_write(args[0] if args else None)
            return
        if event == "os.rename":
            check_write(args[0], "moving files from")
            check_write(args[1], "moving files to")
            return
        if event in ("os.link", "os.symlink"):
            refuse("write", f"creating links is not allowed ({event})")
        if event == "os.chdir":
            q = path_of(args[0] if args else None)
            if q is not None and not allowed(q, _write):
                refuse("write", f"changing to a folder outside the step's output folder is not allowed ({q})")
            return
        if event in _r1:
            check_read(args[0] if args else None, "listing")
            return
        if event in _copy:
            check_read(args[0])
            check_write(args[1])
            return
        if event == "shutil.make_archive":
            check_write(args[0])
            return
        if event == "shutil.unpack_archive":
            check_read(args[0])
            check_write(args[1] if _len(args) > 1 else None)
            return
        if event == "sqlite3.connect":
            db = args[0] if args else None
            if db not in (":memory:", b":memory:", ""):
                check_write(db, "opening a database")
            return

    sys.addaudithook(_hook)


# ------------------------------------------------------------------ running the step
def compile_step(code):
    """The step's code as the body of `custom_step()`, with `global results, units` first so that the code may also
    rebind them. Line numbers stay those of the code as written."""
    mod = ast.parse(code, USER_FILE)
    body = mod.body or [ast.Pass()]
    glob = ast.Global(names=["results", "units"])
    ast.copy_location(glob, body[0])
    extra = {"type_params": []} if sys.version_info >= (3, 12) else {}
    fn = ast.FunctionDef(name="custom_step", args=ast.arguments(posonlyargs=[], args=[], vararg=None, kwonlyargs=[],
                                                                kw_defaults=[], kwarg=None, defaults=[]),
                         body=[glob, *body], decorator_list=[], returns=None, **extra)
    ast.copy_location(fn, body[0])
    tree = ast.Module(body=[fn], type_ignores=[])
    ast.fix_missing_locations(tree)
    return compile(tree, USER_FILE, "exec")


def error_info(exc, code):
    """The exception as the model should read it: type, message and the line of its code where it happened."""
    lines = code.splitlines()
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename == USER_FILE]
    where = frames[-1].lineno if frames else None
    out = {"type": type(exc).__name__, "message": str(exc)[:1500]}
    if where:
        out["line"] = where
        if 0 < where <= len(lines):
            out["code"] = lines[where - 1].strip()[:200]
    tb = traceback.format_exception(type(exc), exc, exc.__traceback__)
    out["traceback"] = "".join(tb)[-2500:]
    return out


def clean_key(k):
    k = str(k)
    if not k or len(k) > 80 or any(c not in KEY_CHARS for c in k) or k in (".", ".."):
        return None
    return k


def collect(results, units, out_dir, np, pd, plt):
    """What `results` holds, written into the output folder; returns (manifest parts, problems)."""
    from matplotlib.figure import Figure
    numbers, texts, tables, figures, problems = [], [], [], [], []
    os.makedirs(os.path.join(out_dir, "tables"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "figures"), exist_ok=True)

    def number(v):
        if isinstance(v, (bool, np.bool_)):
            return float(v)
        if isinstance(v, (int, float, np.integer, np.floating)):
            f = float(v)
            return f if f == f and f not in (float("inf"), float("-inf")) else None
        return "no"

    def put(key, v, depth):
        n = number(v)
        if n != "no":
            numbers.append({"key": key, "value": n})
            return
        if isinstance(v, str):
            texts.append({"key": key, "value": v[:MAX_TEXT]})
            return
        if isinstance(v, dict) and depth < 2:
            for k2, v2 in v.items():
                c = clean_key(k2)
                if c is None:
                    problems.append(f"results[{key!r}] has the key {k2!r}: keys are letters, digits and _.+- (at most "
                                    "80 characters)")
                    continue
                put(f"{key}/{c}", v2, depth + 1)
            return
        if isinstance(v, pd.Series):
            v = v.to_frame()
        if isinstance(v, pd.DataFrame):
            if len(v) > MAX_TABLE_ROWS or v.shape[1] > MAX_TABLE_COLS:
                problems.append(f"results[{key!r}] is a table of {v.shape[0]} x {v.shape[1]}: at most "
                                f"{MAX_TABLE_ROWS} rows and {MAX_TABLE_COLS} columns")
                return
            df = v.reset_index() if not isinstance(v.index, pd.RangeIndex) else v
            f = os.path.join("tables", key.replace("/", "__") + ".csv")
            df.to_csv(os.path.join(out_dir, f), index=False)
            tables.append({"key": key, "file": f, "rows": int(len(df)), "cols": int(df.shape[1]),
                           "columns": [str(c) for c in df.columns][:MAX_TABLE_COLS]})
            return
        if isinstance(v, Figure):
            f = os.path.join("figures", key.replace("/", "__") + ".png")
            v.savefig(os.path.join(out_dir, f), dpi=110, bbox_inches="tight")
            figures.append({"key": key, "file": f})
            return
        problems.append(f"results[{key!r}] is a {type(v).__name__}; give a number, a dict of numbers (one value per "
                        "sample or well), a pandas DataFrame, a matplotlib figure or a short text")

    if not isinstance(results, dict):
        return {}, [f"results must be a dict, not {type(results).__name__}"]
    for k, v in results.items():
        c = clean_key(k)
        if c is None:
            problems.append(f"the result key {k!r} is not allowed: use letters, digits and _.+- (at most 80 characters)")
            continue
        put(c, v, 0)
    if len(numbers) > MAX_NUMBERS:
        problems.append(f"{len(numbers)} numbers: at most {MAX_NUMBERS}; put long lists in a DataFrame")
    clean_units = {}
    for k, u in (units or {}).items() if isinstance(units, dict) else []:
        if clean_key(str(k).replace("/", "_")) and isinstance(u, str):
            clean_units[str(k)] = u[:40]
    return {"numbers": numbers, "texts": texts, "tables": tables, "figures": figures, "units": clean_units}, problems


def main(argv):
    spec_path = argv[1]
    with open(spec_path) as fh:
        spec = json.load(fh)
    out_dir = spec["out_dir"]
    os.chdir(out_dir)
    man_dir = os.path.join(out_dir, ".runner")
    os.makedirs(man_dir, exist_ok=True)
    manifest = {"runner": RUNNER_VERSION, "ok": False, "python": sys.version.split()[0], "hook": bool(spec.get("hook", True))}

    def write_manifest():
        tmp = os.path.join(man_dir, "manifest.tmp")
        with open(tmp, "w") as fh:
            json.dump(manifest, fh, default=str)
        os.replace(tmp, os.path.join(man_dir, "manifest.json"))

    import resource
    import signal
    cap = int(spec.get("max_file_bytes") or 50 * 2 ** 20)
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)      # a file at the cap fails with an error, not a kill
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        cpu = int(spec.get("cpu_s") or 1200)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    except (ValueError, OSError) as e:
        manifest.setdefault("notes", []).append(f"resource limits not fully set: {e}")
    sys.dont_write_bytecode = True
    # + this file: tracebacks of the step's errors quote the runner's lines
    read_roots = _norm_roots(list(spec["read_roots"]) + list(READ_SYSTEM) + [os.path.abspath(__file__)])
    sys.path[:] = [p for p in sys.path if p and any(os.path.realpath(p) == r or os.path.realpath(p).startswith(r + "/")
                                                    for r in read_roots)]
    # the scientist's approved extra packages (extensions.py): after the app's own, so they never replace its packages
    for p in spec.get("extra_paths") or []:
        if p not in sys.path:
            sys.path.append(p)
    try:
        import numpy as np
        import pandas as pd
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import scipy
        import scipy.optimize
        import scipy.stats as stats
    except Exception as e:  # noqa: BLE001
        manifest["error"] = {"type": "SandboxStartError", "message": f"the sandbox could not import the analysis "
                                                                      f"packages: {type(e).__name__}: {e}"}
        write_manifest()
        return 0
    from pathlib import Path

    in_dir = spec["in_dir"]
    inputs = {name: Path(in_dir) / fname for name, fname in (spec.get("inputs") or {}).items()}
    shown = sorted(inputs)
    # a stored table comes in as <id with / as __>.csv: the step may also read it by the name it was given as an input
    # (table:qpcr/replicates) or by its artifact ID (qpcr/replicates)
    for name in list(inputs):
        if name.endswith(".csv") and "__" in name:
            aid = name[:-4].replace("__", "/")
            inputs.setdefault(f"table:{aid}", inputs[name])
            inputs.setdefault(aid, inputs[name])

    def read_table(name, **kw):
        """An input as a DataFrame: CSV, TSV/TXT or Excel, by its name in `inputs` (a stored table also by
        table:<id> or <id>)."""
        if name not in inputs:
            raise KeyError(f"no input {name!r}; inputs are {shown} (a stored table also as table:<id> or <id>)")
        p = inputs[name]
        suf = p.suffix.lower()
        if suf in (".xlsx", ".xlsm", ".xls"):
            return pd.read_excel(p, **kw)
        if suf in (".tsv", ".tab") or (suf == ".txt" and "\t" in p.read_text(errors="replace")[:2000]):
            return pd.read_csv(p, sep="\t", **kw)
        return pd.read_csv(p, **kw)

    try:
        code_obj = compile_step(spec["code"])
    except SyntaxError as e:
        manifest["error"] = {"type": "SyntaxError", "message": str(e.msg), "line": e.lineno,
                             "code": (e.text or "").strip()[:200]}
        write_manifest()
        return 0
    refusals = []
    ns = {"__name__": "custom_step", "__builtins__": __builtins__, "np": np, "pd": pd, "plt": plt, "scipy": scipy,
          "stats": stats, "Path": Path, "inputs": inputs, "read_table": read_table, "results": {}, "units": {}}
    exec(code_obj, ns)                       # defines custom_step(); runs nothing of the step yet
    out, err = TailBuffer(), sys.stderr
    real_out, real_err = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = out
    # frames that are not "who asked": this runner (the hook itself) and the standard library (its site-packages
    # folder excepted)
    stdlib = os.path.dirname(os.__file__)
    skip = (os.path.abspath(__file__), stdlib + "/", os.path.realpath(stdlib) + "/")
    if spec.get("hook", True):
        native = _norm_roots(spec.get("native_roots") or [])
        install_hook(read_roots, _norm_roots([out_dir, "/dev/null"]), native, skip, refusals)
    limit = float(spec.get("timeout_s") or 60)

    def _time_up(signum, frame):
        raise TimeoutError(f"the custom step did not finish within its time limit of {limit:g} s; make it faster or "
                           "work on less data")
    signal.signal(signal.SIGALRM, _time_up)    # the parent kills the process a little later in any case
    t0 = time.monotonic()
    returned, error = None, None
    try:
        signal.setitimer(signal.ITIMER_REAL, limit)
        returned = ns["custom_step"]()
    except BaseException as e:  # noqa: BLE001 - SystemExit and KeyboardInterrupt from the step are its errors too
        error = error_info(e, spec["code"])
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    wall = time.monotonic() - t0
    sys.stdout, sys.stderr = real_out, real_err
    del err
    results = ns.get("results")
    if isinstance(returned, dict) and isinstance(results, dict) and not results:
        results = returned
    manifest.update({"wall_s": round(wall, 3), "stdout_tail": out.buf, "stdout_chars": out.total,
                     "refusals": refusals[:50]})
    if error is None:
        try:
            parts, problems = collect(results, ns.get("units"), out_dir, np, pd, plt)
        except BaseException as e:  # noqa: BLE001
            parts, problems = {}, [f"the results could not be written: {type(e).__name__}: {e}"]
        manifest.update(parts)
        if problems:
            error = {"type": "ResultError", "message": "; ".join(problems[:8])}
        elif not (parts.get("numbers") or parts.get("tables") or parts.get("figures") or parts.get("texts")):
            error = {"type": "ResultError", "message": "the code put nothing in `results`; store each output as "
                                                       "results['name'] = value"}
    manifest["error"] = error
    manifest["ok"] = error is None
    try:
        write_manifest()
    except BaseException as e:  # noqa: BLE001 - e.g. the step filled the output folder; the parent reports it
        real_err.write(f"custom step runner: could not write the manifest: {e}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
