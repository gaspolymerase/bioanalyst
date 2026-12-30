"""Checks that a custom step computes its results from its inputs instead of typing them in.

A custom step is code the model writes (custom_step.py). Nothing stops that code from writing
`results["p"] = 0.03` or a DataFrame of typed numbers: the sandbox contains code, it does not judge it. Two checks
look for that, and each raises a warn finding the agent must acknowledge (it names the lines or the outputs):

- custom.hardcoded_values (static, `hardcoded_values(code)`): numbers typed in the code that reach `results`
  directly or through a variable: results["p"] = 0.03; p = 0.03 ... results["p"] = p; results["t"] =
  pd.DataFrame({"g": g, "v": [1.2, 3.4, 5.6]}); np.array([...]) of typed numbers; results.update({...});
  float("0.03"). Numbers used inside a computation (a threshold, 0.05, 1.96, np.percentile(x, [25, 50, 75]),
  a rolling window) are fine: they are parameters, not results. A scalar stored under a parameter-like key
  (alpha, threshold, cutoff, seed, window, ...) is a recorded parameter and is not flagged.
- custom.output_independent_of_inputs (dynamic, `input_dependence(...)`): the step is run once more on copies of
  its table inputs whose measured (non-integer) values are each changed by 5-25 %; when every number it stores
  comes out the same, and some of them are not whole numbers (counts can rightly stay the same), its numbers do not
  depend on the data. Skipped (inconclusive) when the step has no such table input, the first run took long, or the
  perturbed run fails.
"""

import ast
import math
import re
import shutil
from pathlib import Path

CONSTRUCTORS = {"float", "int", "list", "tuple", "dict", "set", "round", "abs",
                "np.array", "np.asarray", "np.float64", "np.float32", "np.int64", "np.int32",
                "numpy.array", "numpy.asarray", "pd.DataFrame", "pd.Series", "pandas.DataFrame", "pandas.Series",
                "pd.DataFrame.from_dict", "pd.DataFrame.from_records", "decimal.Decimal", "Decimal"}
NUMBER_PARSERS = {"float", "int", "np.float64", "np.float32", "np.int64", "np.int32", "decimal.Decimal", "Decimal"}
SAFE_ATTRS = {"np.nan", "np.inf", "np.NaN", "np.NAN", "numpy.nan", "numpy.inf", "math.nan", "math.inf", "pd.NA",
              "np.pi", "math.pi", "np.e", "math.e"}
PARAM_KEY = re.compile(r"(?:^|_)(?:alpha|threshold|thresh|cutoff|cut|seed|window|bins?|param|params|level|lambda|"
                       r"tolerance|tol|min|max|lower_limit|upper_limit|limit|k|n_perm|n_boot|iterations|version)(?:$|_)",
                       re.I)
_NUM_TEXT = re.compile(r"\s*[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?\s*")


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _is_results(node):
    while isinstance(node, ast.Subscript):
        node = node.value
    return isinstance(node, ast.Name) and node.id == "results"


def _key_of(target):
    if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) and \
            isinstance(target.slice.value, str):
        return target.slice.value
    return None


class _Flow:
    """Flow-insensitive record of what each simple name is assigned (`x = ...`), and of the typed values put into
    names item by item (`out["p"] = 0.03`)."""

    def __init__(self, tree):
        self.assigned = {}        # name -> [expr]
        self.unknown = set()      # names bound some other way (loops, unpacking, augmented, arguments, with)
        self.items = {}           # name -> [expr put in it by subscript assignment or .append/.update]
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if node.value is None:
                    continue
                for t in targets:
                    if isinstance(t, ast.Name):
                        self.assigned.setdefault(t.id, []).append(node.value)
                    elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id != "results":
                        self.items.setdefault(t.value.id, []).append(node.value)
                    else:
                        for n in ast.walk(t):
                            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                                self.unknown.add(n.id)
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                self.unknown.add(node.target.id)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                for n in ast.walk(node.target):
                    if isinstance(n, ast.Name):
                        self.unknown.add(n.id)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                for n in ast.walk(node.optional_vars):
                    if isinstance(n, ast.Name):
                        self.unknown.add(n.id)
            elif isinstance(node, ast.arguments):
                for a in node.posonlyargs + node.args + node.kwonlyargs + [node.vararg, node.kwarg]:
                    if a is not None:
                        self.unknown.add(a.arg)
            elif isinstance(node, ast.NamedExpr):
                self.unknown.add(node.target.id)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                    isinstance(node.func.value, ast.Name) and node.func.value.id != "results" and \
                    node.func.attr in ("append", "extend", "update", "insert") and node.args:
                self.items.setdefault(node.func.value.id, []).append(node.args[-1])

    # ---------------------------------------------------------------- a pure literal
    def literal(self, node, depth=0):
        """(True, how many typed numbers) when `node` is made only of typed constants, else (False, 0)."""
        if depth > 8:
            return False, 0
        if isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, bool) or v is None or isinstance(v, (str, bytes)):
                return True, 0
            if isinstance(v, (int, float, complex)):
                return True, (0 if isinstance(v, float) and not math.isfinite(v) else 1)
            return True, 0
        if isinstance(node, ast.UnaryOp):
            return self.literal(node.operand, depth + 1)
        if isinstance(node, ast.BinOp):
            a, na = self.literal(node.left, depth + 1)
            b, nb = self.literal(node.right, depth + 1)
            return (a and b), (na + nb if a and b else 0)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            n = 0
            for e in node.elts:
                ok, k = self.literal(e, depth + 1)
                if not ok:
                    return False, 0
                n += k
            return True, n
        if isinstance(node, ast.Dict):
            n = 0
            for k, v in zip(node.keys, node.values):
                if k is None:
                    return False, 0
                ok1, _ = self.literal(k, depth + 1)
                ok2, nv = self.literal(v, depth + 1)
                if not (ok1 and ok2):
                    return False, 0
                n += nv
            return True, n
        if isinstance(node, ast.Attribute):
            return (_dotted(node) in SAFE_ATTRS), 0
        if isinstance(node, ast.Call):
            fn = _dotted(node.func)
            if fn not in CONSTRUCTORS:
                return False, 0
            n = 0
            for a in list(node.args) + [k.value for k in node.keywords]:
                if fn in NUMBER_PARSERS and isinstance(a, ast.Constant) and isinstance(a.value, str) and \
                        _NUM_TEXT.fullmatch(a.value):
                    n += 1
                    continue
                ok, k = self.literal(a, depth + 1)
                if not ok:
                    return False, 0
                n += k
            return True, n
        if isinstance(node, ast.Name):
            exprs = self.assigned.get(node.id)
            if not exprs or node.id in self.unknown or node.id in self.items or node.id == "results":
                return False, 0
            n = 0
            for e in exprs:
                ok, k = self.literal(e, depth + 1)
                if not ok:
                    return False, 0
                n = max(n, k)
            return True, n
        return False, 0

    # ---------------------------------------------------------------- the typed parts of a stored value
    def typed_parts(self, node, depth=0):
        """The line numbers and counts of the typed numbers inside a value stored as a result: the value itself when
        it is a literal, else the literal pieces of the containers and table constructors that build it."""
        if depth > 8 or node is None:
            return []
        ok, n = self.literal(node) if not isinstance(node, ast.Name) else (False, 0)
        if ok:
            return [(node.lineno, n)] if n else []
        out = []
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for e in node.elts:
                out += self.typed_parts(e, depth + 1)
        elif isinstance(node, ast.Dict):
            for v in node.values:
                out += self.typed_parts(v, depth + 1)
        elif isinstance(node, ast.IfExp):
            out += self.typed_parts(node.body, depth + 1) + self.typed_parts(node.orelse, depth + 1)
        elif isinstance(node, ast.Call) and _dotted(node.func) in CONSTRUCTORS:
            args = list(node.args) + [k.value for k in node.keywords if k.arg in ("data", None)]
            for a in args:
                out += self.typed_parts(a, depth + 1)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                node.func.attr in ("round", "astype", "copy", "reset_index", "set_index", "T", "to_frame"):
            out += self.typed_parts(node.func.value, depth + 1)      # df.round(3) of a typed table is still typed
        elif isinstance(node, ast.Name) and node.id != "results" and node.id not in self.unknown:
            exprs = self.assigned.get(node.id) or []
            computed = any(not self.literal(e)[0] for e in exprs)
            for e in exprs:
                if computed and isinstance(e, ast.Constant):
                    continue                     # x = 0 then x = <computed>: an initial value, not a typed result
                out += self.typed_parts(e, depth + 1)
            for e in self.items.get(node.id, []):
                out += self.typed_parts(e, depth + 1)
        return out


def _sinks(tree):
    """(value node, key or None) for everything the code stores as a result: assignments to results[...] or to
    results, results.update/setdefault, and the step's own top-level return value (used when results is empty)."""
    out = []
    for sub in ast.walk(tree):
        if isinstance(sub, (ast.Assign, ast.AnnAssign)) and sub.value is not None:
            targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
            for t in targets:
                if isinstance(t, ast.Subscript) and _is_results(t):
                    out.append((sub.value, _key_of(t)))
                elif isinstance(t, ast.Name) and t.id == "results":
                    out.append((sub.value, None))
        elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and _is_results(sub.func.value) and \
                sub.func.attr in ("update", "setdefault") and sub.args:
            key = sub.args[0].value if sub.func.attr == "setdefault" and isinstance(sub.args[0], ast.Constant) else None
            out.append((sub.args[-1], key if isinstance(key, str) else None))

    def returns(stmts):
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(node, ast.Return):
                out.append((node.value, None))
            for field_name in ("body", "orelse", "finalbody"):
                inner = getattr(node, field_name, None)
                if isinstance(inner, list):
                    returns(inner)
            for h in getattr(node, "handlers", None) or []:
                returns(h.body)
    returns(tree.body)
    return out


def hardcoded_values(code):
    """[{line, text, numbers}] for each line whose typed numbers the code stores as results (see the module
    docstring). An empty list when there are none or the code does not parse."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    flow = _Flow(tree)
    lines = code.splitlines()
    hits = {}
    for value, key in _sinks(tree):
        parts = flow.typed_parts(value)
        if not parts:
            continue
        if key and PARAM_KEY.search(key) and sum(n for _, n in parts) == 1 and flow.literal(value)[0]:
            continue                             # a recorded parameter: results["alpha"] = 0.05
        for line, n in parts:
            hits[line] = hits.get(line, 0) + n
    out = []
    for line in sorted(hits):
        text = lines[line - 1].strip() if 0 < line <= len(lines) else ""
        out.append({"line": line, "text": text[:120], "numbers": hits[line]})
    return out


def hardcoded_finding(name, code):
    """The custom.hardcoded_values finding for a step, or None."""
    from .findings import Finding
    hits = hardcoded_values(code)
    if not hits:
        return None
    where = "; ".join(f"line {h['line']}: {h['text']}" for h in hits[:6]) + (f"; and {len(hits) - 6} more lines"
                                                                             if len(hits) > 6 else "")
    return Finding("custom.hardcoded_values", "warn",
                   f"The custom step {name} stores numbers typed into its code instead of computing them from its "
                   f"inputs ({where}). Typed numbers are not measurements: compute them from the inputs and run the "
                   "step again; if they are fixed design values (doses, standard concentrations, a time grid), say "
                   "which and why when acknowledging, and do not report them as results.",
                   [name], {"lines": hits})


# ------------------------------------------------------------------ the dynamic check
TABLE_SUFFIXES = {".csv", ".tsv", ".tab", ".txt"}
MAX_FIRST_RUN_S = 30            # a step slower than this is not run a second time


def _perturb_table(src, dst, rng):
    """Copy a CSV/TSV with each non-integer number changed by 5-25 % (random sign); True when anything changed."""
    import numpy as np
    import pandas as pd
    suf = src.suffix.lower()
    head = src.read_text(errors="replace")[:2000]
    sep = "\t" if suf in (".tsv", ".tab") or (suf == ".txt" and "\t" in head) else ","
    try:
        df = pd.read_csv(src, sep=sep)
    except Exception:  # noqa: BLE001 - not a table: left as it is
        return False
    changed = False
    for c in df.columns:
        col = df[c]
        if not pd.api.types.is_float_dtype(col):
            continue
        vals = col.to_numpy(dtype=float)
        finite = np.isfinite(vals)
        if not finite.any() or np.all(vals[finite] == np.round(vals[finite])):
            continue                             # whole numbers: identifiers, indices or counts; left alone
        f = 1 + rng.uniform(0.05, 0.25, len(vals)) * rng.choice([-1, 1], len(vals))
        df[c] = np.where(finite, vals * f, vals)
        changed = True
    if changed:
        df.to_csv(dst, sep=sep, index=False)
    return changed


def _signature(run):
    """Every number a sandbox run stored: its numbers by key and the numeric cells of its tables."""
    import pandas as pd
    sig = {}
    for n in run.numbers:
        sig[n["key"]] = n["value"]
    for t in run.tables:
        try:
            df = pd.read_csv(Path(run.out_dir) / t["file"])
        except Exception:  # noqa: BLE001
            continue
        for c in df.columns:
            if pd.api.types.is_numeric_dtype(df[c]):
                for i, v in enumerate(df[c].tolist()):
                    sig[f"{t['key']}[{i}].{c}"] = v
    return sig


def _same(a, b):
    if a is None or b is None:
        return a is b
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    if math.isnan(fa) or math.isnan(fb):
        return math.isnan(fa) and math.isnan(fb)
    return math.isclose(fa, fb, rel_tol=1e-9, abs_tol=1e-12)


def input_dependence(code, ins, run, work_dir, run_in_sandbox, timeout_s, extensions=None, seed=0):
    """Run the step again on perturbed copies of its table inputs. Returns {"checked": bool, "independent": bool,
    "perturbed": [input names], "reason": str}. Never raises."""
    import numpy as np
    res = {"checked": False, "independent": False, "perturbed": [], "reason": ""}
    try:
        if run.wall_s > MAX_FIRST_RUN_S:
            res["reason"] = f"the step took {run.wall_s:.0f} s; not run a second time"
            return res
        first = _signature(run)
        if not first or all(isinstance(v, (int, float)) and float(v).is_integer() for v in first.values()
                            if v is not None and not (isinstance(v, float) and math.isnan(v))):
            res["reason"] = "the step stores no non-integer numbers"
            return res
        work_dir = Path(work_dir)
        if work_dir.exists():
            shutil.rmtree(work_dir)
        (work_dir / "in").mkdir(parents=True)
        rng = np.random.default_rng(seed)
        inputs = {}
        for i in ins:
            p = Path(i["path"])
            dst = work_dir / "in" / i["name"]
            if p.suffix.lower() in TABLE_SUFFIXES and _perturb_table(p, dst, rng):
                inputs[i["name"]] = dst
                res["perturbed"].append(i["name"])
            else:
                inputs[i["name"]] = p
        if not res["perturbed"]:
            res["reason"] = "no table input with measured (non-integer) values to perturb"
            return res
        again = run_in_sandbox(code, inputs, work_dir / "out", timeout_s=timeout_s, extensions=extensions)
        if not again.ok:
            res["reason"] = "the step failed on the perturbed inputs: " + (again.error_text() or "")[:200]
            return res
        second = _signature(again)
        res["checked"] = True
        res["independent"] = set(first) == set(second) and all(_same(first[k], second[k]) for k in first)
        return res
    except Exception as e:  # noqa: BLE001 - a check that cannot run says so and changes nothing
        res["reason"] = f"the check could not run ({type(e).__name__}: {e})"
        return res
    finally:
        shutil.rmtree(Path(work_dir), ignore_errors=True)


def independence_finding(name, check):
    from .findings import Finding
    if not check.get("checked") or not check.get("independent"):
        return None
    files = ", ".join(check["perturbed"])
    return Finding("custom.output_independent_of_inputs", "warn",
                   f"The custom step {name} stored the same numbers when the measured values in its inputs ({files}) "
                   "were each changed by 5-25 %: its results do not depend on the data, so they may be typed in or "
                   "computed from something else. Check the code; a step that only counts rows or ranks values can "
                   "rightly give the same numbers (say so when acknowledging).", [name],
                   {"perturbed_inputs": check["perturbed"]})
