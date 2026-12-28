"""An analysis built by hand in the bench, step by step, with no model; the AI can suggest a step, continue from any
point, and hand back.

A manual analysis is an ordinary run folder with a live workspace held by this server. Each step the scientist adds
runs the same tool function the agent calls (tools.execute) against that workspace, and is recorded exactly as an
agent's call would be (an assistant event with the tool call, then its tool event, in trajectory.jsonl), with an
`actor`: "scientist", "ai" or "ai_confirmed". So the bench reads its steps, revise replays and adjusts it, reproduce.py
re-runs it and a workflow saved from it replays like any other.

The steps live in manual.json (the editable list, with an undo stack); trajectory.jsonl is written from it after
every change. Editing, removing or reordering a step re-runs the analysis from the files (a replay into the run
folder); a change that would break a later step is refused with the reason, or made with the steps that need it
when the scientist asks. Finish writes the report from the stored results with no model (finding_cards' sentences)
and the methods, which name who decided each step (whodecides.decisions_text).

Handing over: continue_with_ai runs the agent on the same workspace with the scientist's steps as given (a note in
its instructions, and a guard that refuses redoing them: it asks instead); its steps come back marked as AI steps and
the scientist can take over at any step (stop, then edit or remove). from_run makes a manual analysis of an AI run's
recorded steps (a new version), up to any step.

    palette(assay=None) -> [{assay, label, stages: [{stage, steps: [{op, name, help, kind}]}]}]
    form_for(ws, op, args=None) -> {"op", "name", "help", "params": [row, ...]}
    check_args(ws, op, args) -> clean args (raises ManualError)
    Session.create(run_dir, data_dir, title, ...) / Session.load(run_dir) / get(run_dir)
    session.add / edit / remove / move / reorder / undo / redo / acknowledge / finish / suggest / continue_with_ai
    from_run(src_run, out_dir, upto=None) -> Session
"""

import copy
import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import step_meta as sm
from . import tools as T
from . import whodecides as wd

MANUAL = "manual.json"
DROP_ON_IMPORT = {"finish", "verify", "ask_user", "list_files", "list_artifacts", "read_file", "propose_labels",
                  "propose_plan", "flow_tree"}
# custom_step is offered by hand: the scientist writes the code (a code editor, inputs, a dry run) and it is recorded
# as written by them (custom_step.REVIEWED_BY), with no review card
NOT_BY_HAND = {"finish", "verify", "ask_user", "propose_labels", "propose_plan"}
GENERATED = ("artifacts", "artifacts.json", "findings.json", "recipe.json", "report.md", "METHODS.md", "reproduce.py",
             "critic.json", "final_figures", "environment.json")
UNDO_MAX = 60
_SESSIONS: dict[str, "Session"] = {}
_LOCK = threading.RLock()


class ManualError(ValueError):
    """The step cannot be done this way; the message says why in the scientist's words."""


# ------------------------------------------------------------------ the palette: every step, in bench words
STAGES = (("load", "Load"), ("analysis", "Analyse"), ("setup", "Groups and exclusions"), ("stats", "Statistics"),
          ("output", "Write tables"))
PALETTE_NAMES = {"custom_step": "Your own code (custom step)", "flow_gate": "Gate a population", "flow_gate_2d": "Gate a population in 2-D",
                 "flow_combine": "Combine populations", "flow_cluster": "Cluster a population",
                 "flow_remove": "Remove a population", "flow_metric": "Percent of a population",
                 "compare_groups": "Compare the groups", "write_metrics_csv": "Write the metrics table",
                 "write_values_csv": "Write a table of stored values", "write_stored_table": "Write a stored table", "write_elisa_csv": "Write the concentrations",
                 "flow_write_assignments": "Write each event's population"}
HELP = {"custom_step": "Your own Python for what no built-in step computes: read the inputs, put numbers, tables or figures in results. Try it first; it runs in the sandbox.",
        "flow_load": "Read the FCS files: events, channels and data checks per file.",
        "flow_declare_panel": "Say which stain is on each detector.",
        "flow_compensate": "Remove spillover between fluorescence channels with the files' matrix.",
        "flow_set_transform": "Show a channel on an asinh or log scale; cuts on it are on that scale.",
        "flow_gate": "Cut a population inside its parent on one or more channels.",
        "flow_gate_2d": "Draw a population as a shape on two channels.",
        "flow_combine": "Make a population from others: these minus those.",
        "flow_metric": "One population as a percentage of another, per sample.",
        "compare_groups": "Test the labelled groups on a per-sample value; the test follows the design.",
        "record_conditions": "Record each sample's group and conditions (from Labels).",
        "exclude_samples": "Leave samples out of every result, with the reason.",
        "elisa_analyze": "Fit the standard curve and read each sample's concentration.",
        "write_metrics_csv": "Write the flow metrics per sample to a CSV.",
        "write_stored_table": "Save a table a step stored (a custom step's, for one) as the file the sheet asks for.",
        "write_elisa_csv": "Write each sample's concentration and status to a CSV.",
        "acknowledge": "Say how a finding is handled.",
        "multiplex_compare_groups": "Compare each analyte's concentration between the groups: one test per analyte.",
        "prot_filter": "Filter protein groups: remove contaminants, decoys and site-only hits; keep groups with enough "
                       "valid values.",
        "tumour_tgi": "Tumour growth inhibition on a stated day against the control group."}
ASSAY_NAMES = {"flow": "Flow cytometry", "study": "Groups and statistics", "elisa": "ELISA",
               "platereader": "Plate reader", "plate": "Plate reader", "qpcr": "qPCR", "westernblot": "Western blot",
               "wb": "Western blot", "gel": "DNA gels", "ihc": "Images", "ihc3d": "3-D images",
               "calcium": "Calcium imaging", "scrna": "Single-cell RNA-seq", "bulk": "Bulk RNA-seq",
               "bulkrna": "Bulk RNA-seq", "proteomics": "Proteomics", "prot": "Proteomics",
               "multiplex": "Multiplex immunoassays", "survival": "Survival and tumour growth"}
_FAMILY = {"plate": "platereader", "wb": "westernblot", "bulk": "bulkrna", "prot": "proteomics"}
DETECT_FAMILY = {"if": "ihc", "image": "ihc", "plate": "platereader"}


def family(assay):
    return _FAMILY.get(assay, assay)


def palette_name(op):
    if op in PALETTE_NAMES:
        return PALETTE_NAMES[op]
    m = sm.meta_for(op)
    name = re.sub(r"\s*\([^)]*\{[^}]+\}[^)]*\)", "", m.name)
    name = re.sub(r"\s*\{[^}]+\}", "", name)
    name = re.sub(r"\s+(of|on|for|in|into|to|by)$", "", name.strip())
    return name or op.replace("_", " ").capitalize()


def help_line(op):
    """One line on what the step does, in bench words: the tool's first sentence without code names (a parenthesis
    naming another tool goes; a tool named in the text reads as its palette name)."""
    if op in HELP:
        return HELP[op]
    desc = ((T.TOOLS.get(op) or {}).get("schema") or {}).get("function", {}).get("description", "")
    first = re.split(r"(?<=[.!?])\s", desc.strip(), maxsplit=1)[0] if desc else ""
    first = re.sub(r"\s*\([^()]*\b[a-z0-9]+_[a-z0-9_]+\b[^()]*\)", "", first)
    first = re.sub(r"\b([a-z0-9]+_[a-z0-9_]+)\b",
                   lambda m: f"“{palette_name(m.group(1)).lower()}”" if m.group(1) in T.TOOLS else m.group(1).replace("_", " "),
                   first)
    return first if len(first) <= 170 else first[:166].rsplit(" ", 1)[0] + " …"


def palette(assay=None):
    """Every step a scientist can add, grouped by assay and stage, in bench words. The given assay comes first, then
    the shared groups-and-statistics steps, then the others."""
    groups = {}
    for op in T.TOOLS:
        m = sm.meta_for(op)
        if m.kind == "hidden" or op in NOT_BY_HAND:
            continue
        a = family(m.assay) or "study"
        st = m.kind if m.kind in dict(STAGES) else "analysis"
        groups.setdefault(a, {}).setdefault(st, []).append(
            {"op": op, "name": palette_name(op), "help": help_line(op), "kind": wd.OP_KIND.get(op),
             "kind_label": wd.KIND_LABEL.get(wd.OP_KIND.get(op), "")})
    first = family(DETECT_FAMILY.get(assay, assay)) if assay else None
    order = sorted(groups, key=lambda a: (a != first, a != "study", a == "custom", ASSAY_NAMES.get(a, a)))
    return [{"assay": a, "label": ASSAY_NAMES.get(a, a.capitalize()),
             "stages": [{"stage": k, "label": lab, "steps": groups[a][k]} for k, lab in STAGES if groups[a].get(k)]}
            for a in order]


# ------------------------------------------------------------------ forms from the registry, choices from the data
def _schema(op):
    t = T.TOOLS.get(op)
    if t is None:
        raise ManualError(f"there is no step {op!r}")
    p = t["schema"]["function"]["parameters"]
    return p.get("properties") or {}, set(p.get("required") or [])


def _flow_channels(ws):
    if ws is None or ws.flow is None or not ws.flow.samples:
        return []
    first = next(iter(ws.flow.samples.values()))
    out = []
    for pnn, pns in zip(first.pnn, first.pns):
        stain = ws.flow.panel.get(pnn) or pns or ""
        short = stain.split()[0] if stain else ""
        out.append({"value": short or pnn, "label": f"{stain} ({pnn})" if stain else pnn})
    return out


def _pops(ws, root=True):
    if ws is None or ws.flow is None:
        return []
    return (["root"] if root else []) + list(ws.flow.gates)


def _files(ws, suffixes=None):
    if ws is None:
        return []
    names = ws.file_names()
    if suffixes:
        names = [n for n in names if n.lower().endswith(tuple(suffixes))]
    return names


def per_sample_values(ws):
    """Stored per-sample values that a group comparison can take, as value_id patterns with {sample}."""
    if ws is None:
        return []
    from .tools_study import known_samples
    samples = {str(s) for s in known_samples(ws)}
    from .artifacts import clean_id_part
    clean = {clean_id_part(s) for s in samples} | samples
    pats = {}
    for aid, a in ws.store.items.items():
        if a.kind != "number":
            continue
        parts = aid.split("/")
        for i, p in enumerate(parts):
            if p in clean:
                pat = "/".join(parts[:i] + ["{sample}"] + parts[i + 1:])
                pats[pat] = pats.get(pat, 0) + 1
                break
    return [p for p, n in sorted(pats.items(), key=lambda x: (-x[1], x[0])) if n >= 2][:40]


def _cond_fields(ws):
    if ws is None:
        return []
    return sorted({k for c in ws.conditions.values() for k in (c or {})})


def _qpcr(ws):
    return (ws.assays or {}).get("qpcr") if ws is not None else None


def _groups(ws, field="group"):
    if ws is None:
        return []
    return sorted({str(c.get(field)) for c in ws.conditions.values() if c and c.get(field)})


def stored_tables(ws):
    """The IDs of the tables steps stored, in the order they were stored."""
    if ws is None:
        return []
    return [i for i, a in ws.store.items.items() if a.kind == "table" and a.path]


def stored_table_columns(ws, aid):
    a = ws.store.get(aid) if ws is not None else None
    if a is None or not a.path:
        return []
    import pandas as pd
    try:
        return list(pd.read_csv(Path(ws.store.run_dir) / a.path, nrows=0).columns)
    except Exception:  # noqa: BLE001
        return []


def data_choices(ws, op, key):
    """Choices filled from the data for one parameter: channels, samples, populations, stored values, files."""
    from .tools_study import known_samples
    if op.startswith("flow_") or op in ("write_metrics_csv",):
        if key in ("channel", "x", "y", "channels"):
            return _flow_channels(ws)
        if key in ("parent", "include", "exclude", "numerator", "denominator"):
            return _pops(ws, root=key in ("parent", "include", "denominator"))
        if key == "name" and op == "flow_remove":
            return _pops(ws, root=False)
        if key == "populations":
            return _pops(ws, root=False)
        if key == "files":
            return _files(ws, (".fcs",))
    if key == "samples":
        return sorted(str(s) for s in known_samples(ws)) if ws is not None else []
    if key == "value_id":
        return per_sample_values(ws)
    if op == "write_stored_table" and key == "table":
        return stored_tables(ws)
    if key in ("group_field", "subject_field"):
        return _cond_fields(ws) or (["group"] if key == "group_field" else [])
    if op.startswith("qpcr_"):
        q = _qpcr(ws)
        if key in ("reference_genes", "genes", "targets") and q is not None:
            try:
                return list(q.targets())
            except Exception:  # noqa: BLE001
                return []
        if key == "control_group":
            return _groups(ws)
        if key in ("files",):
            return _files(ws)
    if key in ("plate_file", "layout_file", "standards_file", "kinetic_file", "plate_map", "label_file"):
        return _files(ws, (".csv", ".tsv", ".txt", ".xlsx", ".xls"))
    if key == "plate" and ws is not None:
        got = list(ws.plates)
        pr = (ws.assays or {}).get("platereader")
        got += list(getattr(pr, "plates", {}) or {})
        return got
    if op == "custom_step" and key == "inputs" and ws is not None:
        from .custom_step import input_choices
        return input_choices(ws)
    if key == "files" or key == "images":
        return _files(ws)
    return []


def _row_type(p, sch):
    if p is not None and p.type:
        return p.type
    if sch.get("enum"):
        return "choice"
    typ = sch.get("type")
    typ = typ[0] if isinstance(typ, list) else typ
    return {"number": "number", "integer": "integer", "boolean": "boolean", "string": "text", "array": "list",
            "object": "object"}.get(typ, "text")


WIDE_TEXT = {"report", "reason", "purpose", "handling", "note"}


def _widget(op, key, typ, choices):
    if op == "custom_step" and key == "code":
        return "code"
    if op == "flow_gate" and key == "rules":
        return "rules"
    if typ in ("polygon",) or (op == "flow_gate_2d" and key in ("polygon", "rectangle", "ellipse")):
        return "json"
    if typ == "threshold":
        return "rules"
    if typ == "list":
        return "multi" if choices else "lines"
    if typ == "object":
        if key in ("panel", "conditions", "columns", "standards", "dilutions"):
            return "map"
        return "json"
    if typ == "text" and key in WIDE_TEXT:
        return "longtext"
    return {"number": "number", "integer": "integer", "boolean": "boolean", "choice": "choice"}.get(typ, "text")


def _map_keys(ws, op, key, labels=None):
    if key == "panel":
        return [c["label"].split(" (")[-1].rstrip(")") if "(" in c["label"] else c["value"] for c in _flow_channels(ws)]
    if key == "conditions":
        from .tools_study import known_samples
        got = sorted(str(s) for s in known_samples(ws)) if ws is not None else []
        return got or sorted(labels or {})
    return []


CUSTOM_TEMPLATE = """# Read an input: read_table gives a DataFrame (CSV, TSV, Excel); inputs["{file}"] is its path
df = read_table("{file}")

# Put what you compute in results: a number, {{sample: number}}, a DataFrame or a matplotlib figure
results["rows"] = int(len(df))
# units["rows"] = "wells"
"""


def _defaults_for(ws, op, labels=None, sheet=""):
    """Values a new step starts with, from the data and the labels (never a decision the scientist has to make)."""
    out = {}
    if op == "custom_step":
        tables = [f for f in (ws.file_names() if ws is not None else [])
                  if f.lower().endswith((".csv", ".tsv", ".txt", ".xlsx", ".xls"))]
        out.update({"name": "my_step", "inputs": tables[:1],
                    "code": CUSTOM_TEMPLATE.format(file=tables[0] if tables else "data.csv")})
    if op == "flow_declare_panel" and ws is not None and ws.flow is not None and ws.flow.samples:
        first = next(iter(ws.flow.samples.values()))
        out["panel"] = {p: s for p, s in zip(first.pnn, first.pns) if s and not re.match(r"^(FSC|SSC|Time)", p, re.I)}
    if op == "record_conditions" and labels:
        from .tools_checkpoints import conditions_from_labels
        out["conditions"] = conditions_from_labels(labels)
    if op == "compare_groups":
        if labels:
            from . import stats as stats_mod
            d = stats_mod.choose_design(labels)
            if d.get("design"):
                out["design"] = d["design"]
        out["group_field"] = "group"
        vals = per_sample_values(ws)
        metric = next((v for v in vals if v.startswith("flow/metric/")), vals[0] if vals else None)
        if metric:
            out["value_id"] = metric
            parts = metric.split("/")
            out["name"] = parts[2] if metric.startswith("flow/metric/") and len(parts) > 2 else parts[-1]
    if op == "flow_compensate":
        out["matrix"] = "file"
    if op in ("write_metrics_csv", "write_elisa_csv", "qpcr_write_table", "plate_write_table", "write_stored_table") or \
            op.endswith("_write_table"):
        from .outputs_check import required_outputs
        try:
            wanted = required_outputs(sheet or "", ws.file_names() if ws is not None else [])
        except Exception:  # noqa: BLE001
            wanted = {}
        if wanted:
            fname, cols = next(iter(wanted.items()))
            out["filename"] = fname
            if op == "write_metrics_csv" and ws is not None:
                mets = list(ws.metric_results)
                cols = [c for c in cols if c not in ("subject", "sample")]
                if mets:
                    out["columns"] = {c: (c if c in mets else mets[0]) for c in (cols or mets[:1])}
    if op == "write_stored_table":
        tables = stored_tables(ws)
        if tables:
            out["table"] = tables[-1]
            if out.get("filename"):
                stem = Path(out["filename"]).stem.lower()
                out["table"] = next((t for t in tables if t.rsplit("/", 1)[-1].lower() == stem), tables[-1])
            have = stored_table_columns(ws, out["table"])
            sheet_cols = next(iter(wanted.values())) if wanted else []
            if sheet_cols and all(c in have for c in sheet_cols):
                out["columns"] = list(sheet_cols)
    if op == "write_elisa_csv" and ws is not None and ws.plates:
        out["plate"] = next(iter(ws.plates))
    return out


def form_for(ws, op, args=None, labels=None, sheet="", blank_decisions=False):
    """The form of one step: each parameter in words (name, unit, range, default, what it changes), its widget, the
    choices the data offers, and its current value (args, else a value from the data, else the tool's default)."""
    props, required = _schema(op)
    m = sm.meta_for(op)
    sig = sm._signature_defaults(op)[0]
    reg = {p.key: p for p in m.params}
    start = {} if args else _defaults_for(ws, op, labels, sheet)
    vals = {**start, **(args or {})}
    rows = []
    keys = list(dict.fromkeys([k for k in props if k in required] + [p.key for p in m.params if p.key in props
                                                                       or (op, p.key) == ("flow_gate", "rules")]
                              + list(props)))
    for k in keys:
        sch = props.get(k) or {}
        p = reg.get(k)
        typ = _row_type(p, sch)
        choices = list(p.choices) if p is not None and p.choices else list(sch.get("enum") or [])
        dchoices = data_choices(ws, op, k)
        if typ in ("number", "integer") and dchoices:
            dchoices = []
        dflt = p.default if p is not None and p.default is not sm.MISSING else sig.get(k)
        if dflt is not None and not isinstance(dflt, (str, int, float, bool, list, dict)):
            dflt = None
        widget = _widget(op, k, typ, choices or dchoices)
        val = vals.get(k)
        if blank_decisions and p is not None and p.adjustable and widget not in ("rules",):
            val = None
        row = {"key": k, "name": (p.name if p is not None else k.replace("_", " ").capitalize()),
               "type": typ, "widget": widget, "unit": p.unit if p is not None else "",
               "min": p.min if p is not None else sch.get("minimum"), "max": p.max if p is not None else sch.get("maximum"),
               "step": p.step if p is not None else None, "default": dflt,
               "does": (p.does if p is not None and p.does else (sch.get("description") or "")[:200]),
               "required": k in required, "choices": choices, "data_choices": dchoices, "value": val,
               "advanced": k not in required and p is None and k not in vals}
        if widget == "map":
            row["map_keys"] = _map_keys(ws, op, k, labels)
            if k == "columns":
                row["value_choices"] = list(ws.metric_results) if ws is not None else []
        if widget == "rules":
            row["channels"] = _flow_channels(ws)
            row["does"] = ("Where the gate cuts each channel, on the channel's current scale: type the value, or tick "
                           "Valley for each sample's deepest density valley. Several cuts are combined (AND).")
            rules = val or []
            if blank_decisions:
                rules = [{**r, "threshold": None} for r in rules]
            row["value"] = rules
        rows.append(row)
    return {"op": op, "name": palette_name(op), "title": sm.plain_name(m, vals), "help": help_line(op),
            "kind": wd.OP_KIND.get(op), "kind_label": wd.KIND_LABEL.get(wd.OP_KIND.get(op), ""),
            "assay": family(m.assay), "params": rows, "step_kind": m.kind}


def structure_of(op, args):
    """The part of a held decision the AI chose, in words ("T inside live, on CD3 >")."""
    args = args or {}
    if op == "flow_gate":
        rules = ", ".join(f"{r.get('channel')} {r.get('op', '>')}" for r in args.get("rules") or [])
        return f"{args.get('name')} inside {'all events' if args.get('parent') == 'root' else args.get('parent')}" + \
            (f", on {rules}" if rules else "")
    if op == "flow_gate_2d":
        return f"{args.get('name')} inside {args.get('parent')}, on {args.get('x')} against {args.get('y')}"
    if op == "compare_groups":
        return f"{args.get('value_id')} by {args.get('group_field') or 'group'}"
    return sm.plain_name(sm.meta_for(op), args)


def _num(v, row, where):
    if isinstance(v, bool):
        raise ManualError(f"{where} takes a number")
    if isinstance(v, str):
        if v.strip() in [str(c) for c in row.get("choices") or []] or v.strip() in ("auto", "auto_batch"):
            return v.strip()
        try:
            v = float(v)
        except ValueError:
            raise ManualError(f"{where} takes a number") from None
    f = float(v)
    lo, hi = row.get("min"), row.get("max")
    if (lo is not None and f < lo) or (hi is not None and f > hi):
        unit = f" {row.get('unit')}" if row.get("unit") else ""
        raise ManualError(f"{where} must be between {sm.fmt(lo)} and {sm.fmt(hi)}{unit} (asked {sm.fmt(f)})")
    if row.get("type") == "integer":
        if abs(f - round(f)) > 1e-9:
            raise ManualError(f"{where} takes a whole number")
        return int(round(f))
    return int(f) if f.is_integer() and isinstance(v, int) else f


def check_args(ws, op, args):
    """A step's arguments checked against the registry and the tool's schema: known parameters only, the required ones
    present, numbers inside their ranges, choices among the allowed ones, lists and objects read from text. Returns the
    clean arguments; raises ManualError with every problem."""
    if op not in T.TOOLS:
        raise ManualError(f"there is no step {op!r}")
    props, required = _schema(op)
    form = {r["key"]: r for r in form_for(ws, op, {"_": 1})["params"]}
    problems, out = [], {}
    for k, v in (args or {}).items():
        if k not in props:
            problems.append(f"{palette_name(op)} has no setting {k!r}")
            continue
        row = form.get(k) or {"type": "text", "name": k}
        name = row.get("name") or k
        if v is None or v == "" or v == [] or v == {}:
            continue
        try:
            if row["type"] in ("number", "integer"):
                v = _num(v, row, name)
            elif row["type"] == "boolean":
                if isinstance(v, str):
                    if v.lower() not in ("true", "false", "yes", "no", "1", "0", "on", "off"):
                        raise ManualError(f"{name} is yes or no")
                    v = v.lower() in ("true", "yes", "1", "on")
                v = bool(v)
            elif row["type"] == "choice":
                ch = row.get("choices") or []
                if ch and str(v) not in [str(c) for c in ch]:
                    raise ManualError(f"{name} must be one of {', '.join(map(str, ch))}")
                v = next((c for c in ch if str(c) == str(v)), v)
            elif row["type"] == "list":
                if isinstance(v, str):
                    t = v.strip()
                    v = json.loads(t) if t.startswith("[") else [x.strip() for x in re.split(r"[,\n]", t) if x.strip()]
                if not isinstance(v, list):
                    v = [v]
            elif row["type"] in ("object", "polygon"):
                if isinstance(v, str):
                    try:
                        v = json.loads(v)
                    except json.JSONDecodeError:
                        raise ManualError(f"{name}: write it as JSON") from None
            elif row["type"] == "threshold" or (op == "flow_gate" and k == "rules"):
                v = _check_rules(v, name)
            elif row["type"] == "text" and row.get("choices"):
                if str(v) not in [str(c) for c in row["choices"]]:
                    raise ManualError(f"{name} must be one of {', '.join(map(str, row['choices']))}")
                v = str(v)
            elif isinstance(v, (int, float)) and props.get(k, {}).get("type") == "string":
                v = str(v)
        except ManualError as e:
            problems.append(str(e))
            continue
        except (TypeError, ValueError, json.JSONDecodeError) as e:
            problems.append(f"{name}: {e}")
            continue
        out[k] = v
    for k in required:
        if k not in out:
            problems.append(f"{(form.get(k) or {}).get('name') or k} is needed")
    if problems:
        raise ManualError("; ".join(problems))
    return out


def _check_rules(v, name):
    if isinstance(v, str):
        v = json.loads(v)
    if isinstance(v, dict):
        v = [v]
    if not isinstance(v, list) or not v:
        raise ManualError(f"{name}: give at least one cut (channel, direction and value)")
    out = []
    for r in v:
        if not isinstance(r, dict) or not r.get("channel"):
            raise ManualError(f"{name}: each cut needs a channel")
        op = r.get("op", ">")
        if op not in (">", "<"):
            raise ManualError(f"{name}: the direction is > (above) or < (below)")
        th = r.get("threshold", "auto")
        if th in (None, ""):
            raise ManualError(f"{name}: give the cut on {r['channel']} (a number, or auto for the density valley)")
        if isinstance(th, str) and th not in ("auto",):
            try:
                th = float(th)
            except ValueError:
                raise ManualError(f"{name}: the cut on {r['channel']} is a number or auto") from None
        rr = {"channel": str(r["channel"]), "op": op, "threshold": th}
        if r.get("range"):
            rr["range"] = r["range"]
        out.append(rr)
    return out


# ------------------------------------------------------------------ a look at the data while choosing a cut
def look(ws, op, args):
    """Data hints for a form: for a flow cut, each channel's peaks and valleys inside the parent (per sample and the
    median valley), and its histogram drawn into a scratch folder (nothing is stored in the run)."""
    out = {"hints": [], "figures": []}
    if ws is not None and op == "custom_step":
        # the scientist's "Try it": the code runs once in the sandbox; nothing is stored or recorded
        from .custom_step import CustomStepError, try_code
        a = args or {}
        try:
            out["custom"] = try_code(ws, a.get("name") or "my_step", a.get("code"), a.get("inputs") or [])
        except CustomStepError as e:
            out["custom"] = {"error": str(e)}
        return out
    if ws is None or ws.flow is None or op not in ("flow_gate",):
        return out
    from .artifacts import ArtifactStore
    from .bench import scratch_root
    parent = (args or {}).get("parent") or "root"
    fs = ws.flow
    if parent not in fs.gates and parent != "root":
        return out
    for r in (args or {}).get("rules") or []:
        ch = r.get("channel")
        if not ch:
            continue
        try:
            summ = fs.channel_summary(ch, parent, plot=False)
        except Exception as e:  # noqa: BLE001 - the form says why
            out["hints"].append({"channel": ch, "error": str(e)})
            continue
        valleys = [min(d.get("valleys") or [{}], key=lambda x: x.get("depth", 9)).get("at")
                   for d in summ["samples"].values() if d.get("valleys")]
        valleys = [v for v in valleys if v is not None]
        med = sorted(valleys)[len(valleys) // 2] if valleys else None
        p50 = [d.get("quantiles", {}).get("p50") for d in summ["samples"].values() if d.get("quantiles")]
        hint = {"channel": ch, "label": summ.get("channel"), "valley": med, "valleys": valleys,
                "per_sample": {s: [v.get("at") for v in d.get("valleys") or []] for s, d in summ["samples"].items()},
                "median": sorted(p50)[len(p50) // 2] if p50 else None}
        hint["text"] = (f"Valley at {sm.fmt(med)} (median over samples)" if med is not None else
                        "No valley: one broad peak; cut where the density falls off")
        out["hints"].append(hint)
        try:
            folder = scratch_root() / "manual-look" / f"{int(time.time() * 1000)}"
            folder.mkdir(parents=True, exist_ok=True)
            keep = fs.store
            fs.store = ArtifactStore(folder)
            try:
                fid = fs._hist_figure(fs.channel_index(ch), parent, list(fs.samples))
                path = fs.store.items[fid].path
            finally:
                fs.store = keep
            out["figures"].append({"channel": ch, "path": str((folder / path).relative_to(scratch_root()))})
        except Exception:  # noqa: BLE001 - the numbers are enough
            pass
    return out


# ------------------------------------------------------------------ the session
def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _write(p, obj):
    p = Path(p)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(p)


def _sheet_of(data_dir):
    from .agent import find_sheet
    ws = T.Workspace.__new__(T.Workspace)
    ws.data_dir = Path(data_dir).resolve()
    try:
        name = find_sheet(ws)
        return (ws.data_dir / name).read_text(errors="replace") if name else ""
    except Exception:  # noqa: BLE001
        return ""


def detect_assay(data_dir):
    try:
        from .detect import detect_folder
        a = detect_folder(data_dir).get("assay")
    except Exception:  # noqa: BLE001
        a = None
    if a == "plate":
        names = [p.name.lower() for p in Path(data_dir).iterdir() if p.is_file()]
        if any("standard" in n for n in names) and any("layout" in n for n in names):
            return "elisa"
    return family(DETECT_FAMILY.get(a, a)) if a else None


class Session:
    """One manual analysis: its steps (manual.json), the live workspace they built, and the AI's turn when it has one."""

    def __init__(self, run_dir):
        self.dir = Path(run_dir).resolve()
        self.doc = _read(self.dir / MANUAL) or {}
        if not self.doc:
            raise ManualError("this analysis was not built by hand")
        self.data_dir = Path(self.doc["data_dir"])
        self.lock = threading.RLock()
        self.ws = None
        self.thread = None
        self.stop = False
        self.labels_fn = None           # () -> the run's labels (the web layer: the analysis's current version)
        self.job = None                 # the web layer's Job (status, questions and review cards while the AI works)
        self.ai_error = None
        self.last_bad = None

    # -------------------------------------------------------------- creation and loading
    @classmethod
    def create(cls, run_dir, data_dir, title="", settings=None, decide=None, steps=None, parent=None, assay=None,
               labels=None):
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        data_dir = Path(data_dir).resolve()
        sheet = _sheet_of(data_dir)
        (run_dir / "sheet.md").write_text(sheet)
        doc = {"version": 1, "title": title, "data_dir": str(data_dir), "created": wd.now(), "status": "open",
               "assay": assay or detect_assay(data_dir), "settings": dict(settings or {}),
               "decide": decide or {}, "parent": parent, "steps": [], "undo": [], "redo": [], "next": 1}
        if labels:
            _write(run_dir / "labels.json", {"samples": labels, "confirmed": True, "t": wd.now()})
        for s in steps or []:
            doc["steps"].append(cls._new_step(doc, s))
        _write(run_dir / MANUAL, doc)
        (run_dir / "trajectory.jsonl").write_text("")
        s = cls(run_dir)
        with _LOCK:
            _SESSIONS[str(s.dir)] = s
        s.last_bad = s.rebuild()              # (index, error) of a given step that does not run here, else None
        s.save()
        return s

    @staticmethod
    def _new_step(doc, s):
        sid = f"m{doc.get('next', 1)}"
        doc["next"] = doc.get("next", 1) + 1
        return {"id": sid, "tool": s["tool"], "args": s.get("args") or {}, "actor": s.get("actor") or "scientist",
                "mode": s.get("mode"), "reason": s.get("reason") or "", "from_suggestion": bool(s.get("from_suggestion")),
                "t": s.get("t") or wd.now(), "result": s.get("result") or ""}

    @classmethod
    def load(cls, run_dir):
        s = cls(run_dir)
        s.rebuild()
        return s

    @property
    def steps(self):
        return self.doc["steps"]

    def labels(self):
        if self.labels_fn is not None:
            try:
                got = self.labels_fn()
                if got:
                    return got
            except Exception:  # noqa: BLE001
                pass
        got = _read(self.dir / "labels.json") or {}
        if got.get("samples"):
            return got["samples"]
        try:
            from .versions import labels_from_run
            return labels_from_run(self.dir)
        except Exception:  # noqa: BLE001
            return {}

    def sheet(self):
        p = self.dir / "sheet.md"
        return p.read_text(errors="replace") if p.exists() else ""

    # -------------------------------------------------------------- the workspace
    def _clear(self):
        for n in GENERATED:
            p = self.dir / n
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists():
                p.unlink()
        for name in (self.ws.outputs if self.ws is not None else []):
            q = self.dir / name
            if q.is_file() and q.name not in (MANUAL, "trajectory.jsonl", "job.json", "meta.json"):
                q.unlink()

    def _fresh(self):
        self._clear()
        ws = T.Workspace(self.data_dir, self.dir)
        ws.settings = dict(self.doc.get("settings") or {})
        ws.sheet_text = self.sheet()
        return ws

    def _run_list(self, ws, steps):
        """Run steps in order on ws; returns (index, error text) of the first that fails, else None."""
        from .revise import SKIP_ON_REPLAY
        for i, st in enumerate(steps):
            if st["tool"] in SKIP_ON_REPLAY:
                continue
            ws.current_actor = st.get("actor") or "scientist"     # custom_step.author_of: whose code it is
            try:
                text, err = T.execute(ws, st["tool"], st["args"])
            finally:
                ws.current_actor = None
            if err and st["tool"] == "acknowledge":
                # a finding the verifier raised at Finish: raise it again, then acknowledge it; one the steps no longer
                # raise (an excluded sample, a changed cut) needs no acknowledging
                from . import verifier
                verifier.verify(ws)
                text, err = T.execute(ws, st["tool"], st["args"])
                if err and "no finding" in text:
                    err = False
            if err:
                return i, text
            st["result"] = text[:4000]
        return None

    def rebuild(self, steps=None):
        """Run the steps again from the files into the run folder. Returns None, or (index, error) of the first step
        that no longer runs (the workspace then holds the steps before it)."""
        with self.lock:
            steps = self.steps if steps is None else steps
            self.ws = self._fresh()
            bad = self._run_list(self.ws, steps)
            self._sync_actors()
            self.ws.save_state()
            self.ws.store.save()
            return bad

    def _sync_actors(self):
        self.ws.actors = [{"tool": s["tool"], "actor": s.get("actor") or "scientist", "args": s["args"],
                           "step": s["id"], **({"from_suggestion": True} if s.get("from_suggestion") else {})}
                          for s in self.steps]

    def _push_undo(self, label):
        self.doc.setdefault("undo", []).append({"label": label, "steps": copy.deepcopy(self.steps)})
        self.doc["undo"] = self.doc["undo"][-UNDO_MAX:]
        self.doc["redo"] = []

    def _invalidate(self):
        """An analysis that changed is open again: its report, methods and final figures are written at Finish."""
        for n in ("report.md", "METHODS.md", "reproduce.py", "critic.json"):
            p = self.dir / n
            if p.exists():
                p.unlink()
        shutil.rmtree(self.dir / "final_figures", ignore_errors=True)
        if self.ws is not None:
            self.ws.finished_report = None
            self.ws.finish_attempts = 0
        if self.doc.get("status") == "finished":
            self.doc["status"] = "open"
        self.doc.pop("report_raw", None)

    # -------------------------------------------------------------- saving
    def write_trajectory(self):
        lines = []
        for i, st in enumerate(self.steps, 1):
            call = {"id": f"m{i}", "type": "function",
                    "function": {"name": st["tool"], "arguments": json.dumps(st["args"], default=str)}}
            a = {"event": "assistant", "turn": i, "content": st.get("reason") or "", "tool_calls": [call],
                 "actor": st.get("actor") or "scientist", "manual": True, "step": st["id"], "t": st.get("t")}
            t = {"event": "tool", "turn": i, "name": st["tool"], "is_error": False, "result": (st.get("result") or "")[:4000],
                 "actor": st.get("actor") or "scientist", "manual": True, "step": st["id"], "t": st.get("t")}
            if st.get("from_suggestion"):
                t["from_suggestion"] = True
            lines += [json.dumps(a, default=str), json.dumps(t, default=str)]
        if self.doc.get("status") == "finished" and self.doc.get("report_raw"):
            # Finish as the scientist's last call, so the report's citations link to the stored values
            # (web.raw_report reads the accepted finish call, as for an analysis the agent ran)
            n, who = len(self.steps) + 1, {"actor": "scientist", "manual": True, "step": "finish"}
            call = {"id": f"m{n}", "type": "function",
                    "function": {"name": "finish", "arguments": json.dumps({"report": self.doc["report_raw"]})}}
            lines += [json.dumps({"event": "assistant", "turn": n, "content": "", "tool_calls": [call], **who}),
                      json.dumps({"event": "tool", "turn": n, "name": "finish", "is_error": False,
                                  "result": "report accepted", **who})]
        p = self.dir / "trajectory.jsonl"
        tmp = p.with_name(".trajectory.jsonl.tmp")
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""))
        tmp.replace(p)

    def meta(self):
        m = _read(self.dir / "meta.json", {}) or {}
        ws = self.ws
        fin = bool(ws is not None and ws.finished_report is not None and (self.dir / "report.md").exists())
        m.update({"reason": "finished" if fin else "built by hand", "finished": fin, "mode": "manual", "manual": True,
                  "data_dir": str(self.data_dir), "settings": dict(self.doc.get("settings") or {}),
                  "outputs": list(ws.outputs) if ws is not None else [], "decide": self.doc.get("decide") or {},
                  "report": ws.finished_report if fin else None, "parent": self.doc.get("parent"),
                  "steps": len(self.steps), "actors": {k: sum(1 for s in self.steps if (s.get("actor") or "scientist") == k)
                                                       for k in wd.ACTORS}})
        m.setdefault("model", None)
        return m

    def save(self):
        with self.lock:
            _write(self.dir / MANUAL, self.doc)
            if self.doc.get("status") != "ai":
                self.write_trajectory()
            _write(self.dir / "meta.json", self.meta())

    # -------------------------------------------------------------- the steps
    def _index(self, sid):
        i = next((k for k, s in enumerate(self.steps) if s["id"] == sid), None)
        if i is None:
            raise ManualError(f"no step {sid!r} in this analysis")
        return i

    def _busy(self):
        if self.doc.get("status") == "ai":
            raise ManualError("the AI is working on this analysis: take over first")

    def step_words(self, st):
        return sm.plain_name(sm.meta_for(st["tool"]), st["args"])

    def add(self, tool, args, actor="scientist", mode=None, reason="", from_suggestion=False, at=None):
        """Run one step (the tool the agent would call) on the analysis and record it. at: insert before that step
        (the analysis is re-run from the files); else it runs on the current state and is appended."""
        with self.lock:
            self._busy()
            if tool in NOT_BY_HAND or tool not in T.TOOLS:
                raise ManualError(f"{palette_name(tool) if tool in T.TOOLS else tool} is not a step to add here")
            if mode not in (None, "") and mode not in wd.MODE_LABEL:
                raise ManualError("who decides is one of: " + ", ".join(wd.MODE_LABEL.values()))
            args = check_args(self.ws, tool, args)
            if tool == "compare_groups" and not self.ws.conditions:
                labels = self.labels()
                if labels:          # the statistics come from the labelled design: record the groups first
                    from .tools_checkpoints import conditions_from_labels
                    conds = conditions_from_labels(labels)
                    if conds:
                        self.add("record_conditions", {"conditions": conds}, actor="scientist",
                                 reason="The groups from Labels, recorded before the comparison.")
            if tool == "compare_groups" and not args.get("design"):
                from . import stats as stats_mod
                d = stats_mod.choose_design(self.labels())
                if d.get("design"):
                    args["design"] = d["design"]
            st = self._new_step(self.doc, {"tool": tool, "args": args, "actor": actor, "mode": mode, "reason": reason,
                                           "from_suggestion": from_suggestion})
            before = copy.deepcopy(self.steps)
            if at is None or self._index(at) >= len(self.steps):
                self.ws.current_actor = actor or "scientist"      # custom_step.author_of: whose code it is
                try:
                    text, err = T.execute(self.ws, tool, args)
                finally:
                    self.ws.current_actor = None
                if err:
                    self.doc["next"] -= 1
                    raise ManualError(text.replace("error: ", "", 1))
                st["result"] = text[:4000]
                self.doc.setdefault("undo", []).append({"label": f"add {self.step_words(st)}", "steps": before})
                self.doc["undo"] = self.doc["undo"][-UNDO_MAX:]
                self.doc["redo"] = []
                self.steps.append(st)
                self._sync_actors()
                self.ws.save_state()
                self.ws.store.save()
            else:
                k = self._index(at)
                new = before[:k] + [st] + before[k:]
                bad = self.rebuild(new)
                if bad is not None:
                    self.rebuild(before)
                    self.doc["next"] -= 1
                    raise ManualError(self._broken_words(new, bad))
                self._push_undo(f"add {self.step_words(st)}")
                self.doc["steps"] = new
                self._sync_actors()
                self.ws.save_state()
            self._invalidate()
            self.save()
            return st

    def _broken_words(self, steps, bad):
        i, text = bad
        return f"step {i + 1} ({self.step_words(steps[i])}) would no longer run: {text.replace('error: ', '', 1)[:300]}"

    def _replace(self, new, label):
        bad = self.rebuild(new)
        if bad is not None:
            self.rebuild(self.steps)
            raise ManualError(self._broken_words(new, bad))
        self._push_undo(label)
        self.doc["steps"] = new
        self._sync_actors()
        self.ws.save_state()
        self._invalidate()
        self.save()

    def edit(self, sid, args=None, params=None, actor="scientist", mode=None, keep_actor=False):
        """Change a step's values and re-run the analysis from the files. params: the bench's parameter rows
        ({"cut:CD3": 2.5} for a flow gate, else {key: value}) merged into the step's arguments."""
        with self.lock:
            self._busy()
            k = self._index(sid)
            st = copy.deepcopy(self.steps[k])
            new_args = dict(st["args"])
            if params:
                for key, v in params.items():
                    if key.startswith("cut:") and st["tool"] == "flow_gate":
                        ch = key.split(":", 1)[1]
                        # the bench's cut is on the gating scale: a raw-unit rule loses its units
                        new_args["rules"] = [({**{k: x for k, x in r.items() if k != "units"}, "threshold": v}
                                              if str(r.get("channel")) == ch else r)
                                             for r in new_args.get("rules") or []]
                    elif key == "polygon" and st["tool"] == "flow_gate_2d":
                        new_args["polygon"] = v
                        new_args.pop("rectangle", None)
                        new_args.pop("ellipse", None)
                    elif v is None:
                        new_args.pop(key, None)
                    else:
                        new_args[key] = v
            if args is not None:
                new_args = dict(args)
            new_args = check_args(self.ws, st["tool"], new_args)
            if json.dumps(new_args, sort_keys=True, default=str) == json.dumps(st["args"], sort_keys=True, default=str) \
                    and mode is None:
                raise ManualError("nothing changed")
            changed = json.dumps(new_args, sort_keys=True, default=str) != json.dumps(st["args"], sort_keys=True, default=str)
            st["args"] = new_args
            if changed and not keep_actor:
                st["from_suggestion"] = st.get("actor") in ("ai", "ai_confirmed") and actor == "scientist" or \
                    st.get("from_suggestion", False)
                st["actor"] = actor
                st["t"] = wd.now()
            if mode is not None:
                st["mode"] = mode or None
            new = copy.deepcopy(self.steps)
            new[k] = st
            if not changed:
                self.doc["steps"] = new
                self.save()
                return st
            self._replace(new, f"change {self.step_words(st)}")
            return self.steps[k]

    def set_mode(self, sid, mode):
        with self.lock:
            if mode not in (None, "") and mode not in wd.MODE_LABEL:
                raise ManualError("who decides is one of: " + ", ".join(wd.MODE_LABEL.values()))
            k = self._index(sid)
            self.steps[k]["mode"] = mode or None
            self.save()
            return self.steps[k]

    def remove(self, sid, cascade=False):
        """Take a step out and re-run from the files. A step later ones need is refused with the reason, unless
        cascade: then the steps that no longer run go too."""
        with self.lock:
            self._busy()
            k = self._index(sid)
            gone = [self.steps[k]]
            new = copy.deepcopy(self.steps[:k] + self.steps[k + 1:])
            while True:
                bad = self.rebuild(new)
                if bad is None:
                    break
                if not cascade:
                    self.rebuild(self.steps)
                    i, text = bad
                    raise ManualError(f"{self.step_words(new[i])} needs it ({text.replace('error: ', '', 1)[:200]}): "
                                      "remove that step too, or change it first")
                gone.append(new[bad[0]])
                new = new[:bad[0]] + new[bad[0] + 1:]
            self._push_undo("remove " + ", ".join(self.step_words(g) for g in gone))
            self.doc["steps"] = new
            self._sync_actors()
            self.ws.save_state()
            self._invalidate()
            self.save()
            return [g["id"] for g in gone]

    def move(self, sid, by):
        with self.lock:
            self._busy()
            k = self._index(sid)
            j = max(0, min(len(self.steps) - 1, k + int(by)))
            if j == k:
                raise ManualError("the step is already there")
            new = copy.deepcopy(self.steps)
            new.insert(j, new.pop(k))
            self._replace(new, f"move {self.step_words(new[j])}")
            return j

    def reorder(self, order):
        with self.lock:
            self._busy()
            ids = [s["id"] for s in self.steps]
            if sorted(order) != sorted(ids):
                raise ManualError("give every step once")
            by = {s["id"]: s for s in copy.deepcopy(self.steps)}
            self._replace([by[i] for i in order], "reorder the steps")

    def undo(self):
        with self.lock:
            self._busy()
            if not self.doc.get("undo"):
                raise ManualError("nothing to undo")
            last = self.doc["undo"].pop()
            bad = self.rebuild(last["steps"])
            self.doc.setdefault("redo", []).append({"label": last["label"], "steps": copy.deepcopy(self.steps)})
            self.doc["steps"] = last["steps"] if bad is None else last["steps"][:bad[0]]
            if bad is not None:
                self.rebuild()
            self._sync_actors()
            self.ws.save_state()
            self._invalidate()
            self.save()
            return last["label"]

    def redo(self):
        with self.lock:
            self._busy()
            if not self.doc.get("redo"):
                raise ManualError("nothing to redo")
            nxt = self.doc["redo"].pop()
            self.doc.setdefault("undo", []).append({"label": nxt["label"], "steps": copy.deepcopy(self.steps)})
            self.doc["steps"] = nxt["steps"]
            self.rebuild()
            self._invalidate()
            self.save()
            return nxt["label"]

    def acknowledge(self, key, handling):
        """The scientist says how a finding is handled: recorded as a step (replayed with the others)."""
        if not str(handling or "").strip():
            raise ManualError("say how the finding is handled")
        return self.add("acknowledge", {"key": key, "handling": str(handling).strip()}, actor="scientist")

    # -------------------------------------------------------------- what is open
    def verify(self):
        """Run the verifier over the analysis as it is (as the agent's verify does): its findings join the steps'."""
        from . import verifier
        with self.lock:
            if self.ws is not None and self.doc.get("status") != "ai":
                verifier.verify(self.ws)
                self.ws.save_state()

    def findings(self):
        ws = self.ws
        if ws is None:
            return []
        out = []
        for f in ws.findings.items:
            k = ws.findings.key(f)
            out.append({"key": k, "code": f.code, "severity": f.severity, "message": f.message,
                        "acknowledged": ws.findings.acknowledged.get(k)})
        return out

    def outputs_status(self):
        from .outputs_check import check, required_outputs
        try:
            wanted = required_outputs(self.sheet(), self.ws.file_names())
            probs = check(self.sheet(), self.dir, self.data_dir) if wanted else []
        except Exception:  # noqa: BLE001
            wanted, probs = {}, []
        return {"wanted": {k: list(v) for k, v in wanted.items()}, "problems": probs}

    def state(self):
        """The session for the bench: steps with who decided them, status, undo, open findings, outputs."""
        with self.lock:
            steps = []
            for i, s in enumerate(self.steps):
                m = sm.meta_for(s["tool"])
                steps.append({"id": s["id"], "n": i + 1, "tool": s["tool"], "name": self.step_words(s), "args": s["args"],
                              "actor": s.get("actor") or "scientist", "mode": s.get("mode"),
                              "from_suggestion": bool(s.get("from_suggestion")), "reason": s.get("reason") or "",
                              "kind": m.kind, "decision": wd.OP_KIND.get(s["tool"]), "call": i})
            fnd = self.findings()
            return {"run": self.dir.name, "status": self.doc.get("status"), "assay": self.doc.get("assay"),
                    "steps": steps, "undo": (self.doc.get("undo") or [{}])[-1].get("label") if self.doc.get("undo") else None,
                    "redo": (self.doc.get("redo") or [{}])[-1].get("label") if self.doc.get("redo") else None,
                    "findings": fnd, "open_findings": [f for f in fnd if f["severity"] in ("warn", "block")
                                                       and not f["acknowledged"]],
                    "outputs": self.outputs_status() if self.ws is not None else {},
                    "finished": (self.dir / "report.md").exists(), "decide": self.doc.get("decide") or {},
                    "ai_error": self.ai_error, "title": self.doc.get("title")}

    # -------------------------------------------------------------- finishing without a model
    def report_text(self):
        """The report from the stored results: what was done and by whom (no numbers of its own), then the finding
        cards' sentences (every number a citation of a stored value)."""
        from . import finding_cards
        ws = self.ws
        ws.save_state()
        ws.store.save()
        lines = ["## What was done", ""]
        n = 0
        for s in self.steps:
            m = sm.meta_for(s["tool"])
            if m.kind == "hidden":
                continue
            n += 1
            who = {"scientist": "the scientist", "ai": "the AI", "ai_confirmed": "suggested by the AI, confirmed by the "
                   "scientist"}.get(s.get("actor") or "scientist", "the scientist")
            lines.append(f"{n}. {self.step_words(s)} ({who}{', from an AI suggestion' if s.get('from_suggestion') else ''}).")
        lines += ["", "## Results", ""]
        try:
            res = finding_cards.build(self.dir)
            cards = res.get("findings") or []
        except Exception:  # noqa: BLE001 - the report says what was done; the numbers are in the steps
            cards = []
        if cards:
            for c in cards:
                lines.append(f"- {c.get('raw') or ''}".rstrip())
                st = _stats_raw(c.get("stats") or [])
                if st:
                    lines.append(f"  {st}")
        custom = self._custom_results()
        lines += custom
        written = [o for o in dict.fromkeys(getattr(ws, "outputs", None) or [])]
        if written:
            lines.append("- Files written: " + ", ".join(f"`{o}`" for o in written) + ".")
        if not cards and not custom:
            lines.append("The stored results are listed per step in the bench; no comparison or summary card applies.")
        lines += ["", "This report was built from the stored results without a model: each number is a stored value."]
        return "\n".join(lines) + "\n"

    def _custom_results(self, limit=12):
        """One line per custom step with stored results: its single values cited (so the report marks them † and adds
        the custom-steps section), how many per-sample values it stored, and its tables and figures."""
        ws = self.ws
        lines = []
        for st in getattr(ws, "custom_steps", None) or []:
            ids = [i for i in st.get("outputs") or [] if ws.store.get(i) is not None]
            if not ids:
                continue
            singles, per_sample, files = [], {}, []
            for aid in ids:
                a = ws.store.get(aid)
                parts = aid.split("/")
                if a.kind in ("table", "figure"):
                    files.append(aid)
                elif len(parts) == 3:
                    singles.append(aid)
                else:
                    per_sample[parts[2]] = per_sample.get(parts[2], 0) + 1
            purpose = re.split(r"\.\s", (st.get("purpose") or "").strip(), maxsplit=1)[0].rstrip(".")
            if len(purpose) > 100:
                purpose = purpose[:100].rsplit(" ", 1)[0].rstrip(",;:") + " …"
            bits = [f"{a.split('/')[2].replace('_', ' ')} [[{a}]]" for a in singles[:limit]]
            bits += [f"{k.replace('_', ' ')} for {n} samples (in the bench)" for k, n in per_sample.items()]
            bits += [f"[[{a}]]" for a in files]
            lines.append(f"- Custom step {st.get('name')}" + (f" ({purpose})" if purpose else "") + ": "
                         + "; ".join(bits) + ".")
        return lines

    def finish(self, force=False):
        """Write the report and the methods from the stored results, with no model. Open findings must be handled
        first (acknowledge); outputs the sheet asks for that are missing are listed, and written past only with
        force."""
        with self.lock:
            self._busy()
            self.verify()                    # the verifier's own findings too, before the scientist says it is done
            st = self.state()
            if st["open_findings"]:
                raise ManualError("say how each open finding is handled first: "
                                  + "; ".join(f["message"][:120] for f in st["open_findings"]))
            probs = (st.get("outputs") or {}).get("problems") or []
            if probs and not force:
                raise ManualError("the sheet asks for outputs that are not written yet: "
                                  + ", ".join(f"{p['file']} ({p['problem']})" for p in probs))
            report = self.report_text()
            text, err = T.execute(self.ws, "finish", {"report": report})
            tries = 0
            while err and tries < 6:
                tries += 1
                if "citation" in text and "not found" in text:
                    report = re.sub(r"\[\[[^\]]+\]\]", "", report)
                text, err = T.execute(self.ws, "finish", {"report": report})
            if err:
                raise ManualError(text.replace("error: ", "", 1)[:600])
            from . import environment as env_mod
            from . import methods as methods_mod
            self._sync_actors()
            self.ws.save_state()
            self.doc["status"] = "finished"
            self.doc["report_raw"] = report
            m = self.meta()
            m["environment"] = env_mod.write_run_record(self.ws)
            _write(self.dir / MANUAL, self.doc)
            self.write_trajectory()
            _write(self.dir / "meta.json", m)
            methods_mod.write_methods(self.dir)
            return {"finished": True, **(self.ws.finished_report or {})}

    # -------------------------------------------------------------- the AI: the next step
    def suggest(self, ask=None, text="", op=None, args=None):
        """The next step, with its values and a reason: from the model (checked against the registry and the data),
        or from the steps' own rules when there is no model or its answer does not fit. op: the scientist chose the
        step and asks only for its values (args: what they filled in already, kept)."""
        with self.lock:
            if op:
                got = values_for(self, op, args or {})
                got["form"] = form_for(self.ws, op, got["args"], self.labels(), self.sheet())
                got["name"] = sm.plain_name(sm.meta_for(op), got["args"])
                return {**got, "via": "rules", "note": None}
            note, via, got = None, "rules", None
            if ask is not None:
                try:
                    reply = ask(next_prompt(self, text))
                except Exception as e:  # noqa: BLE001 - the rules answer
                    reply = None
                    note = f"The model did not answer ({type(e).__name__}); suggested from the steps' own rules."
                if reply:
                    from .bench_suggest import parse
                    raw = parse(reply)
                    if raw.get("op"):
                        try:
                            if raw["op"] in NOT_BY_HAND or raw["op"] not in T.TOOLS or sm.meta_for(raw["op"]).kind == "hidden":
                                raise ManualError(f"{raw['op']} is not a step to add")
                            args = check_args(self.ws, raw["op"], raw.get("args") or {})
                            got = {"op": raw["op"], "args": args, "reason": str(raw.get("reason") or "")[:400]}
                            via = "model"
                        except ManualError as e:
                            note = f"The model's suggestion did not fit ({e}); suggested from the steps' own rules."
                    elif raw.get("done"):
                        got = {"op": None, "args": {}, "reason": str(raw.get("reason") or "")[:400]}
                        via = "model"
                    elif note is None:
                        note = "The model's answer was not usable; suggested from the steps' own rules."
            if got is None:
                got = rules_next(self)
            if got.get("op"):
                got["form"] = form_for(self.ws, got["op"], got["args"], self.labels(), self.sheet())
                got["name"] = sm.plain_name(sm.meta_for(got["op"]), got["args"])
            return {**got, "via": via, "note": note}

    # -------------------------------------------------------------- the AI: continuing from here
    def given(self):
        """The steps the AI must keep: the scientist's and the confirmed ones, and any step marked "I decide"."""
        out = {}
        for i, s in enumerate(self.steps, 1):
            if s.get("mode") == "manual" or (s.get("actor") in ("scientist", "ai_confirmed") and s.get("mode") != "auto"):
                out[wd.step_key(s["tool"], s["args"])] = (i, self.step_words(s), s["args"])
        return out

    def continue_note(self, note=""):
        lines = []
        for i, s in enumerate(self.steps, 1):
            m = sm.meta_for(s["tool"])
            who = wd.ACTORS.get(s.get("actor") or "scientist", "you").replace("you", "the scientist")
            lines.append(f"{i}. {self.step_words(s)}: {s['tool']}({json.dumps(s['args'], default=str)[:240]}) [{who}]"
                         + (" (bookkeeping)" if m.kind == "hidden" else ""))
        return CONTINUE_NOTE.format(steps="\n".join(lines) or "(none yet)",
                                    focus=f", with this in mind: \"{note.strip()[:400]}\"" if note and note.strip() else "")

    def continue_with_ai(self, client, cfg, review_handler=None, ask_handler=None, event_log=None, note="",
                         on_done=None, wait=False):
        """The agent continues from the current workspace and steps (in a thread). Its steps come back marked as the
        AI's; take_over() stops it at its next step."""
        from .agent import Agent
        with self.lock:
            self._busy()
            self.stop = False
            self.ai_error = None
            self.doc["status"] = "ai"
            mark = len((self.dir / "trajectory.jsonl").read_text().splitlines()) if (self.dir / "trajectory.jsonl").exists() else 0
            self.save()
            ws = self.ws
            ws.review_handler, ws.ask_handler, ws.event_log = review_handler, ask_handler, event_log
            step_modes = {wd.step_key(s["tool"], s["args"]): s["mode"] for s in self.steps if s.get("mode")}
            ws.decider = wd.Decider(ws, cfg.decide or {}, steps=step_modes, assay=self.doc.get("assay"),
                                    given=self.given())
            ws.stop_requested = lambda: self.stop
            extra = self.continue_note(note)

        def work():
            meta = {}
            try:
                meta = Agent(ws, cfg, client).run(extra)
            except Exception as e:  # noqa: BLE001 - the session says what stopped the AI
                self.ai_error = f"{type(e).__name__}: {e}"
            with self.lock:
                if str(meta.get("reason", "")).startswith("error"):
                    self.ai_error = meta["reason"]
                ws.decider = None
                ws.stop_requested = None
                self.import_ai(mark, meta)
            if on_done is not None:
                on_done(self)
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        if wait:
            self.thread.join()
        return self.thread

    def take_over(self, wait_s=60):
        """Stop the AI at its next step; its steps so far stay, marked as the AI's."""
        self.stop = True
        th = self.thread
        if th is not None and th.is_alive():
            th.join(wait_s)
        return self.state()

    def import_ai(self, mark, meta=None):
        """The AI's calls since `mark` (trajectory lines) become steps marked as its own (or the scientist's where a
        decide card made them theirs); its raw log is kept in agent_log.jsonl."""
        tp = self.dir / "trajectory.jsonl"
        lines = tp.read_text().splitlines() if tp.exists() else []
        new = lines[mark:]
        with open(self.dir / "agent_log.jsonl", "a") as f:
            f.write("\n".join(new) + ("\n" if new else ""))
        pending, content = {}, ""
        for line in new:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("event") == "assistant":
                pending, content = {}, (e.get("content") or "").strip()
                for c in e.get("tool_calls") or []:
                    pending.setdefault(c["function"]["name"], []).append(c["function"]["arguments"])
            elif e.get("event") == "tool":
                args_text = pending[e["name"]].pop(0) if pending.get(e["name"]) else None
                if args_text is None or e.get("is_error") or e["name"] in DROP_ON_IMPORT or e["name"].startswith("review_"):
                    continue
                if "args" in e:
                    args_text = e["args"]
                try:
                    args = json.loads(args_text or "{}")
                except json.JSONDecodeError:
                    continue
                st = self._new_step(self.doc, {"tool": e["name"], "args": args, "actor": e.get("actor") or "ai",
                                               "reason": content[:600], "from_suggestion": e.get("from_suggestion"),
                                               "result": e.get("result") or "", "t": e.get("t")})
                content = ""
                self.steps.append(st)
        fin = self.ws.finished_report is not None and (self.dir / "report.md").exists()
        self.doc["status"] = "finished" if fin else "open"
        self.doc["ai_runs"] = self.doc.get("ai_runs", 0) + 1
        # handed back: what the AI's turn put on the workspace goes (its critic, the review pauses), so a report the
        # scientist finishes is written with no model and asks for no review
        for k, v in (("critic", None), ("critic_issues", None), ("review_handler", None), ("ask_handler", None),
                     ("interactive", False), ("decider", None), ("stop_requested", None), ("_review_reminded", False)):
            setattr(self.ws, k, v)
        self._sync_actors()
        self.ws.save_state()
        _write(self.dir / MANUAL, self.doc)
        self.write_trajectory()
        m = self.meta()
        if meta:
            m["model"] = meta.get("model") or m.get("model")
            m["ai_reason"] = meta.get("reason")
        _write(self.dir / "meta.json", m)
        if fin:
            from . import methods as methods_mod
            methods_mod.write_methods(self.dir)


def _stats_raw(parts):
    """A finding card's statistics line as report text: separators as semicolons, and a cited p-value keeps its
    "p =" (the citation renders as the bare stored value)."""
    out = []
    for p in parts:
        if "cite" in p:
            t = str(p.get("t") or "")
            out.append(("p = " if re.match(r"^p\s*[=<]", t) else "") + f"[[{p['cite']}]]")
        else:
            out.append(str(p.get("t") or "").replace(" · ", "; "))
    return "".join(out).strip()


CONTINUE_NOTE = """

This analysis was started by the scientist by hand in BioAnalyst's bench. These steps are already done and their
results are in the workspace (do not load the files again and do not redo them):
{steps}
They are given: keep them as they are. If a finding contradicts one of them, do not change it yourself: call ask_user
with the change you propose and why, and follow the answer. Continue the analysis from here{focus}: the remaining
steps, the outputs the sheet asks for, verify, acknowledge open findings and finish with the report.
"""


# ------------------------------------------------------------------ the next step: the model's prompt, the rules
def next_prompt(session, text=""):
    ws = session.ws
    done = [{"n": i + 1, "op": s["tool"], "name": session.step_words(s), "args": s["args"]}
            for i, s in enumerate(session.steps)]
    assay = session.doc.get("assay")
    pal = []
    for g in palette(assay)[:2]:
        for stg in g["stages"]:
            for st in stg["steps"]:
                f = form_for(ws, st["op"], None, session.labels(), session.sheet())
                pal.append({"op": st["op"], "name": st["name"], "help": st["help"],
                            "params": [{k: r[k] for k in ("key", "name", "type", "unit", "min", "max", "choices",
                                                          "data_choices", "required") if r.get(k) not in (None, "", [])}
                                       for r in f["params"] if not r.get("advanced")]})
    data = {"files": ws.file_names()[:40]}
    if ws.flow is not None:
        data["channels"] = [c["label"] for c in _flow_channels(ws)]
        data["populations"] = _pops(ws)
    data["per_sample_values"] = per_sample_values(ws)[:12]
    fnd = [f["message"][:200] for f in session.findings() if f["severity"] in ("warn", "block")][:6]
    return ("You help a bench scientist who is building an analysis by hand, one step at a time. Propose the single "
            "next step: one of the steps listed, with its parameter values (inside the ranges and choices given, "
            "using the data's own names), and one or two sentences of reason in plain words.\n\n"
            f"Experiment sheet:\n{session.sheet()[:2500]}\n\nSteps done so far (JSON): {json.dumps(done, default=str)[:4000]}\n"
            f"The data: {json.dumps(data, default=str)[:2000]}\nOpen findings: {json.dumps(fnd)}\n"
            + (f"The scientist says: \"{text.strip()[:600]}\"\n" if text and text.strip() else "")
            + f"\nSteps that can be added (JSON): {json.dumps(pal, default=str)[:9000]}\n\n"
            'Reply with JSON only: {"op": "<step>", "args": {...}, "reason": "..."}, or {"done": true, "reason": "..."} '
            "when the analysis is complete and only the report is left.")


VIABILITY = re.compile(r"^(pi|dapi|7-?aad|live/?dead|zombie|fvs|viability|sytox|l/d|ld)\b", re.I)
POP_NAMES = {"cd3": "T", "cd19": "B", "b220": "B", "cd4": "CD4", "cd8": "CD8", "cd11b": "myeloid", "nk1.1": "NK",
             "cd56": "NK", "cd14": "mono", "ly6g": "neutrophil", "cd45.1": "donor", "foxp3": "Treg"}


def _done(session, tool, **match):
    for s in session.steps:
        if s["tool"] == tool and all(s["args"].get(k) == v for k, v in match.items()):
            return s
    return None


def _valley(ws, ch, parent):
    try:
        summ = ws.flow.channel_summary(ch, parent, plot=False)
    except Exception:  # noqa: BLE001
        return None, None
    vals, tails = [], []
    for d in summ["samples"].values():
        if d.get("valleys"):
            vals.append(min(d["valleys"], key=lambda v: v.get("depth", 9))["at"])
        t = (d.get("tail") or d.get("falloff") or {})
        if isinstance(t, dict) and t:
            tails.append(next(iter(t.values())))
    if vals:
        return float(sorted(vals)[len(vals) // 2]), "valley"
    if tails and all(isinstance(x, (int, float)) for x in tails):
        return float(sorted(tails)[len(tails) // 2]), "falloff"
    return None, None


def _flow_next(session):
    ws, fs = session.ws, session.ws.flow
    if fs is None:
        return {"op": "flow_load", "args": {}, "reason": "Start by reading the FCS files: events, channels and the "
                                                          "data checks for each file."}
    if not fs.panel:
        panel = _defaults_for(ws, "flow_declare_panel").get("panel") or {}
        if panel:
            return {"op": "flow_declare_panel", "args": {"panel": panel},
                    "reason": "Record the panel so each detector is named by its stain (taken from the files' own "
                              "stain names; check them against the sheet)."}
    spill = any(s.spillover for s in fs.samples.values())
    if spill and not fs.compensation and not _done(session, "flow_compensate"):
        return {"op": "flow_compensate", "args": {"matrix": "file"},
                "reason": "The files carry a spillover matrix: compensate before any gate."}
    stains = {p: (st or "") for p, st in fs.panel.items()}
    gated_ch = {str(r.get("channel")).lower() for g in fs.gates.values() for r in g.get("rules") or []}

    def gated(pnn, stain):
        short = stain.split()[0].lower() if stain else ""
        return pnn.lower() in gated_ch or (short and short in gated_ch) or stain.lower() in gated_ch
    viab = next(((p, s) for p, s in stains.items() if VIABILITY.match(s or "")), None)
    if viab and not gated(*viab):
        ch = viab[1].split()[0]
        th, how = _valley(ws, ch, "root")
        return {"op": "flow_gate", "args": {"name": "dead", "parent": "root",
                                            "rules": [{"channel": ch, "op": ">", "threshold": th if th is not None else "auto"}]},
                "reason": (f"Remove dead cells first: {ch} has a valley at {sm.fmt(th)} between live and dead events."
                           if how == "valley" else f"Remove dead cells first, cutting {ch} where its density falls off.")}
    parent = "root"
    if "dead" in fs.gates:
        if "live" not in fs.gates:
            return {"op": "flow_combine", "args": {"name": "live", "include": ["root"], "exclude": ["dead"]},
                    "reason": "Live cells are all events minus the dead ones; the lineage gates go inside them."}
        parent = "live"
    for p, s in stains.items():
        if not s or (viab and p == viab[0]) or gated(p, s):
            continue
        short = s.split()[0]
        th, how = _valley(ws, short, parent)
        if th is None:
            continue
        name = POP_NAMES.get(short.lower(), short)
        return {"op": "flow_gate", "args": {"name": name, "parent": parent,
                                            "rules": [{"channel": short, "op": ">", "threshold": th}]},
                "reason": f"{short} has a valley at {sm.fmt(th)} inside {parent}: {name} cells are above it."}
    from .outputs_check import required_outputs
    wanted = required_outputs(session.sheet(), ws.file_names())
    cols = [c for cs in wanted.values() for c in cs if c not in ("subject", "sample")]
    if not ws.metric_results:
        leaf = [g for g in fs.gates if g not in ("dead", "live")]
        if leaf:
            num = leaf[0]
            name = next((c for c in cols if num.lower() in c.lower()), f"pct_{num.lower()}_of_{parent}")
            return {"op": "flow_metric", "args": {"name": name, "numerator": num, "denominator": parent},
                    "reason": f"Report {num} as a percentage of {parent} per sample."}
    return None


def rules_next(session):
    """The next step from the steps' own rules (no model): per assay, the usual order of an analysis; then the group
    comparison when the labels have groups, the tables the sheet asks for, and Finish."""
    ws = session.ws
    assay = session.doc.get("assay")
    got = None
    if assay == "flow" or ws.flow is not None:
        got = _flow_next(session)
    elif assay == "elisa" or ws.plates:
        if not ws.plates:
            files = ws.file_names()
            pick = lambda w: next((f for f in files if w in f.lower()), None)  # noqa: E731
            args = {k: v for k, v in (("plate_file", pick("plate")), ("layout_file", pick("layout")),
                                      ("standards_file", pick("standard"))) if v}
            from .start_sheet import ANALYTE
            m = re.search(r"1:(\d+)\s+dilution|diluted\s+1:(\d+)", session.sheet())
            if m:
                args["dilution"] = int(m.group(1) or m.group(2))
            a = ANALYTE.search(session.sheet())
            if a:
                args["analyte"] = a.group(1)
            got = {"op": "elisa_analyze", "args": args,
                   "reason": "Fit the standard curve to the standards and read each sample from it; samples outside "
                             "the quantifiable range are reported as such, never extrapolated."}
    elif assay == "qpcr":
        q = _qpcr(ws)
        if q is None:
            got = {"op": "qpcr_load", "args": {}, "reason": "Read the Cq values, summarise replicates and check the "
                                                             "no-template controls and melt curves."}
        elif not _done(session, "qpcr_relative_expression"):
            targets = []
            try:
                targets = list(q.targets())
            except Exception:  # noqa: BLE001
                pass
            refs = [t for t in targets if t.upper() in ("GAPDH", "ACTB", "B2M", "HPRT1", "TBP", "RPLP0", "18S", "UBC",
                                                        "YWHAZ", "PPIA")]
            groups = _groups(ws) or sorted({str(v.get("group")) for v in session.labels().values() if v.get("group")})
            ctrl = next((g for g in groups if re.match(r"(?i)(wt|control|ctrl|vehicle|veh|untreated|naive|mock|dmso|pbs)",
                                                       g)), groups[0] if groups else None)
            if not ws.conditions and session.labels():
                from .tools_checkpoints import conditions_from_labels
                return {"op": "record_conditions", "args": {"conditions": conditions_from_labels(session.labels())},
                        "reason": "Record the groups from Labels before relative expression."}
            if refs:
                got = {"op": "qpcr_relative_expression",
                       "args": {"reference_genes": refs, **({"control_group": ctrl} if ctrl else {})},
                       "reason": f"Normalise to {' and '.join(refs)} (reference genes on the plate)"
                                 + (f" against {ctrl}." if ctrl else ".")}
    if got is None:
        got = _common_next(session)
    if got is None and not session.steps:
        used = {s["tool"] for s in session.steps}
        for g in palette(assay)[:1]:
            for stg in g["stages"]:
                for st in stg["steps"]:
                    if st["op"] not in used and stg["stage"] == "load":
                        return {"op": st["op"], "args": _defaults_for(ws, st["op"]), "reason": st["help"]}
    if got is None:
        return {"op": None, "args": {}, "reason": "The analysis has its steps: handle the open findings, then Finish "
                                                  "writes the report and the methods."}
    return got


def values_for(session, op, args):
    """The AI's values for a step the scientist chose: what the rules would propose for it, the cut at each channel's
    valley for a flow gate, else the values the data give; what the scientist filled in already is kept."""
    ws = session.ws
    if op not in T.TOOLS:
        raise ManualError(f"there is no step {op!r}")
    out = dict(_defaults_for(ws, op, session.labels(), session.sheet()))
    reason = help_line(op)
    nxt = rules_next(session)
    if nxt.get("op") == op:
        out.update(nxt["args"])
        reason = nxt.get("reason") or reason
    if op == "flow_gate" and ws.flow is not None:
        parent = args.get("parent") or out.get("parent") or ("live" if "live" in ws.flow.gates else "root")
        rules = [dict(r) for r in (args.get("rules") or out.get("rules") or []) if r.get("channel")]
        said = []
        for r in rules:
            if r.get("threshold") in (None, ""):
                th, how = _valley(ws, r["channel"], parent)
                r["threshold"] = th if th is not None else "auto"
                said.append(f"{r['channel']} {'has a valley at ' + sm.fmt(th) if how == 'valley' else 'falls off at ' + sm.fmt(th) if th is not None else 'has no clear valley (the density valley is used)'}")
            r.setdefault("op", ">")
        if rules:
            out["rules"] = rules
            out["parent"] = parent
            if said:
                reason = "; ".join(said) + f" inside {parent}."
        if not args.get("name") and not out.get("name") and rules:
            ch = str(rules[0]["channel"]).split()[0]
            out["name"] = POP_NAMES.get(ch.lower(), ch)
    for k, v in args.items():
        if v not in (None, "", [], {}) and k != "rules":
            out[k] = v
    return {"op": op, "args": out, "reason": reason}


def _common_next(session):
    ws = session.ws
    from .outputs_check import required_outputs
    labels = session.labels()
    groups = {str(v.get("group")) for v in (labels or {}).values() if v.get("group") and (v.get("control") or "none") == "none"}
    vals = per_sample_values(ws)
    if len(groups) >= 2 and vals and not _done(session, "compare_groups"):
        f = form_for(ws, "compare_groups", None, labels, session.sheet())
        args = {r["key"]: r["value"] for r in f["params"] if r["value"] not in (None, "", [], {})}
        if args.get("value_id") and args.get("name"):
            return {"op": "compare_groups", "args": args,
                    "reason": f"Compare {', '.join(sorted(groups))} on {args['value_id'].replace('/{sample}', '')}: "
                              "the test follows the labelled design, with samples as replicates."}
    wanted = required_outputs(session.sheet(), ws.file_names())
    missing = [n for n in wanted if not (session.dir / n).exists()]
    if missing:
        for op in ("write_metrics_csv", "write_elisa_csv", "qpcr_write_table", "plate_write_table"):
            if (op == "write_metrics_csv" and ws.metric_results) or (op == "write_elisa_csv" and ws.plates) or \
                    (op == "qpcr_write_table" and _qpcr(ws) is not None):
                args = _defaults_for(ws, op, labels, session.sheet())
                args["filename"] = missing[0]
                if op == "write_metrics_csv" and not args.get("columns") and ws.metric_results:
                    m = next(iter(ws.metric_results))
                    args["columns"] = {m: m}
                return {"op": op, "args": args, "reason": f"The sheet asks for {missing[0]}."}
    return None


# ------------------------------------------------------------------ sessions by run folder
def get(run_dir, load=True):
    key = str(Path(run_dir).resolve())
    with _LOCK:
        s = _SESSIONS.get(key)
        if s is None and load:
            if not (Path(run_dir) / MANUAL).exists():
                raise ManualError("this analysis was not built by hand")
            s = Session.load(run_dir)
            _SESSIONS[key] = s
        return s


def forget(run_dir=None):
    with _LOCK:
        if run_dir is None:
            _SESSIONS.clear()
        else:
            _SESSIONS.pop(str(Path(run_dir).resolve()), None)


def is_manual(run_dir):
    return (Path(run_dir) / MANUAL).exists()


def from_run(src_run, out_dir, upto=None, title="", settings=None, decide=None):
    """A manual analysis of another analysis's recorded steps (a new version): its calls are run again from the files
    with the scientist's earlier review decisions in them (revise's replay), and become steps that keep who decided
    them. upto: the call index of the last step to keep (None: all)."""
    from . import revise
    src = Path(src_run)
    meta0 = _read(src / "meta.json", {}) or {}
    data_dir = meta0.get("data_dir") or (_read(src / "job.json", {}) or {}).get("data_dir")
    if not data_dir:
        raise ManualError("the analysis does not say where its files are")
    src_actors = wd.actors(src)
    calls = revise._calls(src)
    src_modes = wd.run_doc(src).get("steps") or {}          # who decides each step, set on the analysis's bench
    tmp = Path(out_dir) / ".from-run"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        ws, errors, _ = revise._replay(src, tmp, [])
        ran = wd.explicit_actors(tmp)
        srcs = _replay_sources(tmp)
    finally:
        pass
    steps = []
    for j, (name, args, actor, fs) in enumerate(ran):
        i = srcs[j] if j < len(srcs) else None
        if name in DROP_ON_IMPORT or name.startswith("review_") or name in revise.SKIP_ON_REPLAY:
            continue
        if upto is not None and i is not None and i > upto:
            break
        a = src_actors[i] if i is not None and i < len(src_actors) else {"actor": actor or "ai", "from_suggestion": fs}
        reason = ""
        steps.append({"tool": name, "args": args, "actor": actor or a["actor"],
                      "from_suggestion": fs or a.get("from_suggestion"), "reason": reason,
                      "mode": src_modes.get(wd.step_key(name, args))})
    shutil.rmtree(tmp, ignore_errors=True)
    labels = (_read(src / "labels.json") or {}).get("samples")
    s = Session.create(out_dir, data_dir, title=title or (_read(src / "job.json", {}) or {}).get("title") or src.name,
                       settings=settings if settings is not None else meta0.get("settings") or {},
                       decide=decide, steps=steps, parent=src.name, labels=labels)
    bad = s.last_bad
    if bad is not None:                      # keep the steps that run here; the rest the scientist redoes
        s.doc["steps"] = s.steps[:bad[0]]
        s.rebuild()
    s.save()
    return s, len(calls)


def _replay_sources(run_dir):
    """The source call index of each successful call a revise replay wrote (its "src" field), in order."""
    out = []
    for e in wd._events(run_dir):
        if e.get("event") == "tool" and not e.get("is_error"):
            out.append(e.get("src"))
    return out
