"""The notebook's kernel: one Python process per open notebook that keeps its variables between cells, like Jupyter's
(no Jupyter: the protocol is JSON lines on the child's stdin and stdout). A cell's printed output, its last expression
(a DataFrame as a table), its matplotlib figures (PNG) and its error come back; a running cell can be stopped (SIGINT)
and the kernel restarted. The code is the scientist's own, run on their computer with BenchAnalyst's Python and
packages, in the notebook's folder; it is not sandboxed (a custom step is: custom_step.py)."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

MARK = "\x1eBAK\x1e"                 # the protocol's lines start with this; anything else on stdout is the cell's
PACKAGE_ROOT = str(Path(__file__).resolve().parents[1])
TEXT_MAX = 40_000
ROWS_MAX = 200

CHILD = r'''
import ast, base64, contextlib, io, json, signal, sys, time, traceback
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
MARK, TEXT_MAX, ROWS_MAX = %r, %d, %d
proto = sys.stdout
ns = {"__name__": "__main__"}
busy = [False]

def on_sigint(signum, frame):
    if busy[0]:
        raise KeyboardInterrupt
signal.signal(signal.SIGINT, on_sigint)

def plotted(v):                # what a plot call returns (axes, a list or dict of them): the figure says it
    from matplotlib.artist import Artist
    if isinstance(v, Artist):
        return True
    vals = list(v.values()) if isinstance(v, dict) else list(v) if isinstance(v, (list, tuple)) else None
    return bool(vals) and all(isinstance(x, Artist) for x in vals)

def show(v):
    try:
        import pandas as pd
        if isinstance(v, pd.Series):
            v = v.to_frame()
        if isinstance(v, pd.DataFrame):
            import numpy as np
            df = v.head(ROWS_MAX)
            idx = [str(i) for i in df.index]
            fmt = lambda x: "" if x is None or (isinstance(x, (float, np.floating)) and x != x) else (
                f"{float(x):.6g}" if isinstance(x, (float, np.floating)) else str(x))
            rows = [[fmt(x) for x in r] for r in df.astype(object).values.tolist()]
            return {"kind": "table", "columns": [str(c) for c in df.columns], "index": idx, "rows": rows,
                    "shape": list(v.shape)}
    except Exception:
        pass
    t = repr(v)
    return {"kind": "text", "text": t[:TEXT_MAX] + ("\n…" if len(t) > TEXT_MAX else "")}

for line in sys.stdin:
    req = json.loads(line)
    out, err = io.StringIO(), io.StringIO()
    res, error, t0 = None, None, time.time()
    busy[0] = True
    try:
        tree = ast.parse(req["code"], "<cell>", "exec")
        last = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last = ast.Expression(tree.body.pop().value)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            exec(compile(tree, "<cell>", "exec"), ns)
            if last is not None:
                v = eval(compile(last, "<cell>", "eval"), ns)
                if v is not None and not plotted(v):
                    res = show(v)
    except KeyboardInterrupt:
        error = "Stopped."
    except BaseException as e:
        tb = traceback.TracebackException.from_exception(e)
        tb.stack = traceback.StackSummary.from_list([f for f in tb.stack if f.filename == "<cell>"
                                                     or "site-packages" in f.filename or "benchanalyst" in f.filename])
        error = "".join(tb.format())
    finally:
        busy[0] = False
    figs = []
    for n in plt.get_fignums():
        try:
            b = io.BytesIO()
            plt.figure(n).savefig(b, format="png", dpi=110, bbox_inches="tight")
            figs.append(base64.b64encode(b.getvalue()).decode())
        except Exception:
            pass
    plt.close("all")
    o, e = out.getvalue(), err.getvalue()
    proto.write(MARK + json.dumps({"id": req.get("id"), "ok": error is None, "stdout": o[-TEXT_MAX:],
                                   "stderr": e[-TEXT_MAX:], "result": res, "figures": figs, "error": error,
                                   "wall_s": round(time.time() - t0, 3)}) + "\n")
    proto.flush()
''' % (MARK, TEXT_MAX, ROWS_MAX)


class KernelError(RuntimeError):
    pass


class Kernel:
    def __init__(self, cwd):
        self.cwd = Path(cwd)
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.proc = None
        self.count = 0
        self.started = None

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        env = {**os.environ, "PYTHONPATH": PACKAGE_ROOT + os.pathsep + os.environ.get("PYTHONPATH", ""),
               "PYTHONUNBUFFERED": "1", "MPLBACKEND": "Agg"}
        self.proc = subprocess.Popen([sys.executable, "-u", "-c", CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, cwd=str(self.cwd), env=env, text=True, bufsize=1)
        self.count, self.started = 0, time.time()

    def run(self, code, cell_id=None):
        """Run one cell; blocks until it finishes (or is stopped). Returns the cell's outputs."""
        with self.lock:
            if not self.alive():
                self.start()
            self.count += 1
            try:
                self.proc.stdin.write(json.dumps({"id": cell_id, "code": str(code)}) + "\n")
                self.proc.stdin.flush()
            except BrokenPipeError:
                raise KernelError("the kernel stopped; restart it") from None
            extra = []
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    raise KernelError("the kernel stopped (" + ("".join(extra)[-2000:] or "no message") + "); "
                                      "restart it")
                if line.startswith(MARK):
                    got = json.loads(line[len(MARK):])
                    if extra:              # output written outside sys.stdout (a C library), in order
                        got["stdout"] = "".join(extra) + got.get("stdout", "")
                    got["count"] = self.count
                    return got
                extra.append(line)

    def interrupt(self):
        if self.alive():
            self.proc.send_signal(signal.SIGINT)
            return True
        return False

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001 - it is gone either way
                pass
        self.proc = None


_KERNELS: dict[str, Kernel] = {}
_LOCK = threading.Lock()


def kernel_for(key, cwd):
    with _LOCK:
        k = _KERNELS.get(key)
        if k is None:
            k = _KERNELS[key] = Kernel(cwd)
        return k


def restart(key, cwd):
    with _LOCK:
        k = _KERNELS.pop(key, None)
    if k is not None:
        k.stop()
    return kernel_for(key, cwd)


def stop_all():
    with _LOCK:
        ks = list(_KERNELS.values())
        _KERNELS.clear()
    for k in ks:
        k.stop()
