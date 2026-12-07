"""Steps added to a finished analysis: what a request in words asks for that no parameter of the recorded steps answers
("the DEG in each population, disease vs control"), planned from what the run stored and checked against the step
registry and the data before anything runs. Applied as a new version without the model (revise's add_calls change),
whose report gains a section with the added results, every number cited; Auto mode's exploration (explore.py) plans
its standard extended analyses with the same functions.

What the planner knows comes from the run folder only: the recorded conditions (recipe.json), the cell types with
their cells per sample (scrna/annotation/proportions), the tests already run (the scRNA recipe's ops).

    context(run_dir_or_ws) -> {"assay", "cell_types", "cells", "fields", "contrast", "tested", ...}
    plan_de(ctx, cell_types=None, contrast=None, min_cells=10) -> ([call], [not testable: {cell_type, reason}])
    plan_composition(ctx, contrast=None) -> [call]
    from_words(run_dir, text, doc) -> {"steps": [call], "show": [figure], "skipped": [...], "intents": [...]}
    validate(items, run_dir, doc=None) -> (calls, dropped)    model-proposed steps, checked and completed
    section(ws, changes) -> the report's "Added steps" section (registered with revise as ADDED_SECTIONS)

A call is {"tool", "args", "title" (bench words), "why"}.
"""

import json
import re
from pathlib import Path

from . import step_meta as sm
from .artifacts import clean_id_part

MIN_CELLS = 10                  # scrna_pseudobulk_de's default: cells of the type a sample needs to count
MIN_SAMPLES = 2                 # samples per group a test needs (assays/scrna.py MIN_REPLICATES)
FDR = 0.05                      # the threshold the scRNA tests store their counts at
CONTROL = re.compile(r"^(normal|control|controls|ctrl|healthy|wt|wild[- ]?type|vehicle|untreated|mock|sham|naive|"
                     r"baseline|placebo|non[- ]?cf|pbs|dmso)$", re.I)
# the steps a request may add, per assay: what each answers, in the scientist's words
ADDABLE = {
    "scrna_pseudobulk_de": {"assay": "scrna", "answers": "genes that differ between two groups of samples in one "
                            "cell type (pseudobulk: donors are the replicates)"},
    "scrna_composition": {"assay": "scrna", "answers": "whether the share of each cell type differs between groups"},
    "compare_groups": {"assay": "*", "answers": "whether a per-sample value differs between groups"},
}
DE_WORDS = re.compile(r"\b(degs?|differential(ly)?[\s-]+express\w*|differential\s+expression|de\s+genes?|pseudo-?bulk|"
                      r"genes?\s+(that\s+)?(change|differ|go\s+up|go\s+down)|expression\s+(change|difference)s?|"
                      r"up-?\s*regulated|down-?\s*regulated)\b", re.I)
DE_WORD_CS = re.compile(r"\bDE\b")
EACH_WORDS = re.compile(r"\b(each|every|all|per)\s+(population|cell[\s-]*type|cluster|type)s?\b", re.I)
COMPOSITION_WORDS = re.compile(r"\b(composition|proportions?|abundance|frequenc(y|ies)|shares?\s+of)\b", re.I)
LABELLED_WORDS = re.compile(r"\b(label+ed|named|annotated)\s+(population|cell[\s-]*type|cluster)s?|"
                            r"\b(population|cell[\s-]*type)s?\s+(figure|plot|umap|map|picture)s?|\bumap\b", re.I)


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError, ValueError):
        return default


# ------------------------------------------------------------------ what the run offers to plan with
def context(target):
    """From a run folder (or a live workspace, for Auto mode): the assay, the recorded conditions and their fields
    with levels, the cell types with cells per sample, the tests already run and the default contrast."""
    import pandas as pd
    if hasattr(target, "store"):                     # a live workspace
        ws = target
        rec = {"assays": {k: v.recipe() for k, v in ws.assays.items() if hasattr(v, "recipe")},
               "conditions": ws.conditions, "excluded": ws.excluded}
        store = ws.store
        run_dir = Path(ws.out_dir)
    else:
        run_dir = Path(target)
        rec = _read(run_dir / "recipe.json", {}) or {}
        from .artifacts import ArtifactStore
        store = ArtifactStore.load(run_dir) if (run_dir / "artifacts.json").exists() else None
    conds = rec.get("conditions") or {}
    excluded = set(map(clean_id_part, (rec.get("excluded") or {})))
    fields = {}
    for s, c in conds.items():
        if clean_id_part(s) in excluded:
            continue
        for k, v in (c or {}).items():
            if k in ("subject", "sample", "animal", "donor", "replicate", "control", "units", "pair"):
                continue
            fields.setdefault(k, set()).add(str(v))
    fields = {k: sorted(v, key=lambda g: (not CONTROL.match(g.strip()), g)) for k, v in fields.items()
              if 1 < len(v) < max(3, len(conds))}
    ops = ((rec.get("assays") or {}).get("scrna") or {}).get("ops") or []
    assay = "scrna" if ops else next(iter(rec.get("assays") or {}), "flow" if rec.get("flow") else None)
    out = {"assay": assay, "run_dir": str(run_dir), "conditions": conds, "excluded": sorted(excluded),
           "fields": fields, "cell_types": [], "cells": {}, "tested_de": [], "composition": [], "contrast": None,
           "sample_values": {}}
    if assay != "scrna" or store is None:
        return out

    def table(aid):
        a_ = store.get(aid)
        if a_ is None or not a_.path or not (Path(store.run_dir) / a_.path).exists():
            return None
        return pd.read_csv(Path(store.run_dir) / a_.path, dtype=str)
    # per-sample columns of the cells' metadata (an obs column the tests may compare: condition, disease, ...)
    st = table("scrna/samples")
    if st is not None and "sample" in st.columns:
        for col in st.columns:
            if col == "sample" or col in fields:
                continue
            vals = {clean_id_part(s): str(v) for s, v in zip(st["sample"], st[col])
                    if clean_id_part(s) not in excluded and str(v) not in ("nan", "")}
            levels = sorted(set(vals.values()), key=lambda g: (not CONTROL.match(g.strip()), g))
            if 1 < len(levels) < max(3, len(vals)):
                fields[col] = levels
                out["sample_values"][col] = vals
    for aid in list(store.items):                    # the groups of a composition test (stored with it)
        if re.match(r"^scrna/composition/[^/]+/samples$", aid):
            t = table(aid)
            if t is not None and {"sample", "group"} <= set(t.columns):
                out.setdefault("composition_groups", {})[aid.split("/")[2]] = dict(zip(t["sample"], t["group"]))
    a = store.get("scrna/annotation/proportions")
    if a is not None and a.path and (Path(store.run_dir) / a.path).exists():
        t = pd.read_csv(Path(store.run_dir) / a.path)
        if {"sample", "cell_type", "n_cells"} <= set(t.columns):
            out["cell_types"] = sorted(t["cell_type"].astype(str).unique(), key=lambda x: -t.loc[
                t["cell_type"].astype(str) == x, "n_cells"].sum())
            for r in t.itertuples():
                out["cells"].setdefault(str(r.cell_type), {})[clean_id_part(str(r.sample))] = int(r.n_cells)
    for o in ops:
        if o.get("op") == "pseudobulk_de":
            out["tested_de"].append((str(o.get("cell_type")).lower(), clean_id_part(
                o.get("name") or f"{o.get('group_b')}_vs_{o.get('group_a')}")))
        elif o.get("op") == "composition":
            out["composition"].append({"group_key": o.get("group_key") or _field_of(o, fields),
                                       "group_a": o.get("group_a"), "group_b": o.get("group_b"), "name": o.get("name")})
    out["contrast"] = c = _default_contrast(out)
    if c and c["group_key"] not in fields:          # a test's groups from an obs column the run did not store per sample
        fields[c["group_key"]] = [c["group_a"], c["group_b"]]
    return out


def _field_of(op, fields):
    """The condition field whose levels are a recorded test's groups (a test given groups from the conditions)."""
    want = {str(op.get("group_a")), str(op.get("group_b"))}
    return next((k for k, v in fields.items() if want <= set(v)), "group" if "group" in fields else None)


def _default_contrast(ctx):
    """The contrast a request means when it names none: the composition test's, else the two-level field (control
    first as the reference)."""
    for c in reversed(ctx["composition"]):
        if c.get("group_key") and c.get("group_a") is not None and c.get("group_b") is not None:
            return {"group_key": c["group_key"], "group_a": str(c["group_a"]), "group_b": str(c["group_b"]),
                    "name": c.get("name")}
    two = {k: v for k, v in ctx["fields"].items() if len(v) == 2}
    pick = "group" if "group" in two else (next(iter(two)) if two else None)
    if pick is None:
        return None
    a, b = two[pick]
    return {"group_key": pick, "group_a": a, "group_b": b, "name": None}


def _groups_of(ctx, key, contrast=None):
    """{sample: group} for a field: the recorded conditions, else the samples' metadata (an obs column), else the
    groups stored with a composition test of that contrast."""
    got = {clean_id_part(s): str(c.get(key)) for s, c in ctx["conditions"].items()
           if key in (c or {}) and clean_id_part(s) not in set(ctx["excluded"])}
    if got:
        return got
    if key in (ctx.get("sample_values") or {}):
        return dict(ctx["sample_values"][key])
    comp = (ctx.get("composition_groups") or {}).get(_contrast_name(contrast)) if contrast else None
    return {clean_id_part(s): str(g) for s, g in (comp or {}).items()}


def _contrast_name(con):
    return clean_id_part(con.get("name") or f"{con['group_b']}_vs_{con['group_a']}")


def _title(tool, args):
    return sm.plain_name(sm.meta_for(tool), args)


# ------------------------------------------------------------------ plans
def plan_de(ctx, cell_types=None, contrast=None, min_cells=MIN_CELLS):
    """Pseudobulk DE for each cell type with at least MIN_SAMPLES samples per group that have min_cells of it, between
    the contrast's groups, donors (samples) as replicates; types already tested in this contrast are left out.
    Returns (calls, not testable [{cell_type, reason}])."""
    con = contrast or ctx.get("contrast")
    if not con or not ctx["cell_types"]:
        return [], []
    grp = _groups_of(ctx, con["group_key"], con)
    name = _contrast_name(con)
    done = {ct for ct, c in ctx["tested_de"] if c == name}
    want = ctx["cell_types"] if cell_types is None else [t for t in ctx["cell_types"]
                                                         if t.lower() in {c.lower() for c in cell_types}]
    calls, skipped = [], []
    for ct in want:
        if ct.lower() in done or ct.lower() in ("unknown", "removed", "unassigned"):
            continue
        per = ctx["cells"].get(ct) or {}
        na = sum(1 for s, n in per.items() if grp.get(s) == con["group_a"] and n >= min_cells)
        nb = sum(1 for s, n in per.items() if grp.get(s) == con["group_b"] and n >= min_cells)
        if na < MIN_SAMPLES or nb < MIN_SAMPLES:
            skipped.append({"cell_type": ct, "reason": f"{na} {con['group_a']} and {nb} {con['group_b']} samples have "
                                                        f"at least {min_cells} cells of this type (a test needs "
                                                        f"{MIN_SAMPLES} per group)"})
            continue
        args = {"cell_type": ct, "group_key": con["group_key"], "group_a": con["group_a"], "group_b": con["group_b"]}
        if con.get("name"):
            args["name"] = con["name"]
        if min_cells != MIN_CELLS:
            args["min_cells"] = int(min_cells)
        calls.append({"tool": "scrna_pseudobulk_de", "args": args, "title": _title("scrna_pseudobulk_de", args),
                      "why": f"{con['group_b']} vs {con['group_a']} in {ct}: {nb} and {na} samples with at least "
                             f"{min_cells} cells, the samples as replicates (pseudobulk)."})
    return calls, skipped


def plan_composition(ctx, contrast=None):
    con = contrast or ctx.get("contrast")
    if not con or not ctx["cell_types"]:
        return []
    name = _contrast_name(con)
    if any(clean_id_part(c.get("name") or f"{c.get('group_b')}_vs_{c.get('group_a')}") == name
           for c in ctx["composition"]):
        return []
    args = {"group_key": con["group_key"], "group_a": con["group_a"], "group_b": con["group_b"]}
    if con.get("name"):
        args["name"] = con["name"]
    return [{"tool": "scrna_composition", "args": args, "title": _title("scrna_composition", args),
             "why": f"Whether each cell type's share of the cells differs, {con['group_b']} vs {con['group_a']}, "
                    "with the samples as replicates."}]


def _step_with(doc, op):
    return next((s for s in (doc or {}).get("steps") or [] if s["op"] == op), None)


def _cell_types_named(ctx, text):
    t = (text or "").lower()
    return [ct for ct in ctx["cell_types"] if re.search(rf"\b{re.escape(ct.lower())}s?\b", t)]


def from_words(run_dir, text, doc=None):
    """The steps (and figures) the scientist's words ask for, planned from the run (no model): DE per population,
    a composition test, the labelled population figure. Returns {"steps", "show", "skipped", "intents"}."""
    ctx = context(run_dir)
    out = {"steps": [], "show": [], "skipped": [], "intents": []}
    t = text or ""
    if ctx["assay"] != "scrna":
        return out
    if LABELLED_WORDS.search(t):
        out["intents"].append("labelled populations")
        st = _step_with(doc, "scrna_annotate")
        fig = next((f for f in (st or {}).get("figures") or [] if f["id"] == "scrna_umap"), None)
        if st is not None:
            out["show"].append({"step": st["id"], "name": st["name"], "figure": "scrna_umap",
                                "tab": (fig or {}).get("tab") or "Cell types", "drawn": fig is not None,
                                "why": "The cell types named in this step, on the UMAP, with their labels."})
    if DE_WORDS.search(t) or DE_WORD_CS.search(t):
        out["intents"].append("differential expression per population")
        named = _cell_types_named(ctx, t)
        calls, skipped = plan_de(ctx, cell_types=named if named and not EACH_WORDS.search(t) else None)
        out["steps"] += calls
        out["skipped"] += skipped
        if not ctx.get("contrast"):
            out["skipped"].append({"reason": "no two groups of samples are recorded to compare (set them in Labels)"})
    if COMPOSITION_WORDS.search(t):
        out["intents"].append("composition")
        out["steps"] += plan_composition(ctx)
    return out


# ------------------------------------------------------------------ checking steps a model proposed
def _level(ctx, key, v):
    """A group the model named, matched to a recorded level (case, 'control' words, the other level)."""
    levels = ctx["fields"].get(key) or []
    if v is None:
        return None
    s = str(v).strip()
    for lv in levels:
        if lv.lower() == s.lower():
            return lv
    if CONTROL.match(s):
        hit = [lv for lv in levels if CONTROL.match(lv)]
        if hit:
            return hit[0]
    return None


def validate(items, run_dir, doc=None):
    """Steps a model proposed ({"tool", "args", "why"}), checked against the registry and the data and completed:
    an unknown tool, one this analysis cannot add, an unknown cell type or group, or a population without enough
    samples is dropped with the reason; "each"/"all" cell types become one call per testable population; missing
    groups take the default contrast. Returns (calls, dropped)."""
    from .tools import TOOLS
    ctx = context(run_dir)
    kept, dropped = [], []
    seen = set()
    for it in items or []:
        if not isinstance(it, dict):
            dropped.append({"reason": "a step that is not an object"})
            continue
        tool = str(it.get("tool") or it.get("op") or it.get("step") or "").strip()
        args = it.get("args") if isinstance(it.get("args"), dict) else {}
        why = re.sub(r"\s+", " ", str(it.get("why") or it.get("reason") or "")).strip()[:400]
        if tool not in TOOLS:
            dropped.append({"tool": tool, "reason": f"there is no step {tool!r}"})
            continue
        spec = ADDABLE.get(tool)
        if spec is None or spec["assay"] not in ("*", ctx["assay"]):
            dropped.append({"tool": tool, "reason": f"{_title(tool, args)} cannot be added to this analysis here"})
            continue
        props = TOOLS[tool]["schema"]["function"]["parameters"].get("properties") or {}
        unknown = [k for k in args if k not in props]
        if unknown:
            dropped.append({"tool": tool, "reason": f"{_title(tool, args)} has no {', '.join(map(repr, unknown))}"})
            continue
        got = []
        if tool in ("scrna_pseudobulk_de", "scrna_composition"):
            con = dict(ctx.get("contrast") or {})
            key = args.get("group_key") or con.get("group_key")
            if key not in ctx["fields"]:
                dropped.append({"tool": tool, "reason": f"no recorded condition {key!r} to compare "
                                                        f"(fields: {', '.join(ctx['fields']) or 'none'})"})
                continue
            ga = _level(ctx, key, args.get("group_a")) if args.get("group_a") is not None else None
            gb = _level(ctx, key, args.get("group_b")) if args.get("group_b") is not None else None
            levels = ctx["fields"][key]
            if key != con.get("group_key"):
                con = {"group_key": key, "group_a": levels[0], "group_b": levels[-1], "name": None}
            if (args.get("group_a") is not None and ga is None) or (args.get("group_b") is not None and gb is None):
                dropped.append({"tool": tool, "reason": f"groups {args.get('group_a')!r} / {args.get('group_b')!r} are "
                                                        f"not levels of {key} ({', '.join(levels)})"})
                continue
            if ga is None and gb is not None:
                ga = next((lv for lv in levels if lv != gb), None)
            if gb is None and ga is not None:
                gb = next((lv for lv in levels if lv != ga), None)
            con = {"group_key": key, "group_a": ga or con["group_a"], "group_b": gb or con["group_b"],
                   "name": args.get("name") or (con.get("name") if (ga, gb) in ((None, None), (con.get("group_a"),
                                                                                             con.get("group_b"))) else None)}
            if tool == "scrna_composition":
                got = plan_composition(ctx, con)          # a test already in the analysis is not added again
            else:
                ct = str(args.get("cell_type") or "each").strip()
                every = ct.lower() in ("each", "all", "every", "*", "all cell types", "each cell type",
                                       "every cell type", "each population", "all populations")
                names = None if every else [ct]
                if not every and not any(ct.lower() == x.lower() for x in ctx["cell_types"]):
                    dropped.append({"tool": tool, "reason": f"no cell type {ct!r} (cell types: "
                                                            f"{', '.join(ctx['cell_types'][:20])})"})
                    continue
                mc = args.get("min_cells", MIN_CELLS)
                try:
                    mc = max(1, min(500, int(mc)))
                except (TypeError, ValueError):
                    mc = MIN_CELLS
                got, skipped = plan_de(ctx, cell_types=names, contrast=con, min_cells=mc)
                for s in skipped:
                    dropped.append({"tool": tool, "cell_type": s["cell_type"], "reason": s["reason"]})
                if args.get("method") in ("moderated_t", "nb_glm", "welch"):
                    for c in got:
                        c["args"]["method"] = args["method"]
            if not got and tool == "scrna_composition":
                dropped.append({"tool": tool, "reason": "this composition test is already in the analysis"})
        else:
            need = TOOLS[tool]["schema"]["function"]["parameters"].get("required") or []
            missing = [k for k in need if args.get(k) in (None, "", [], {})]
            if missing:                      # it would fail when run, and the new version would only say "added"
                dropped.append({"tool": tool, "reason": f"{_title(tool, args)} needs {', '.join(missing)}"
                                + (": say which samples are in which group" if tool == "compare_groups" else "")})
                continue
            got = [{"tool": tool, "args": args, "title": _title(tool, args), "why": why}]
        for c in got:
            k = json.dumps([c["tool"], c["args"]], sort_keys=True, default=str)
            if k in seen:
                continue
            seen.add(k)
            if why:
                c["why"] = why if c["tool"] != "scrna_pseudobulk_de" else f"{why} {c['why']}".strip()
            kept.append(c)
    return kept, dropped


# ------------------------------------------------------------------ the added results in the report
def _num(store, aid):
    a = store.get(aid)
    return a.value if a is not None and a.kind == "number" and a.value is not None else None


def de_lines(store, calls, prefix="added"):
    """Report lines for pseudobulk DE calls, every number a citation of a stored value; (lines, tested count)."""
    lines, tested = [], 0
    for c in calls:
        a = sm.call_args(c["args"])
        ct = clean_id_part(a.get("cell_type"))
        hit = [k for k in store.items if k.lower() == f"scrna/de/{a['contrast']}/{ct}/status".lower()]
        if not hit:
            lines.append(f"- {a.get('cell_type')}: not run.")
            continue
        base = hit[0][:-len("/status")]
        status = store.get(hit[0]).value
        if status != "tested":
            lines.append(f"- {a.get('cell_type')}: not tested ([[{hit[0]}]]).")
            continue
        tested += 1
        top = []
        t = store.get(f"{base}/table")
        if t is not None and t.path:
            import pandas as pd
            try:
                df = pd.read_csv(Path(store.run_dir) / t.path).head(3)
                for g in df["gene"].astype(str):
                    gid = f"{base}/{clean_id_part(g)}"
                    if store.get(f"{gid}/fdr") is not None and _num(store, f"{gid}/fdr") < FDR:
                        top.append(f"*{g}* (log2FC [[{gid}/log2fc]], FDR [[{gid}/fdr]])")
            except Exception:  # noqa: BLE001 - the counts stand without the top genes
                top = []
        lines.append(f"- **{a.get('cell_type')}**: [[{base}/n_sig]] genes at BH FDR below [[{prefix}/fdr_threshold]] "
                     f"([[{base}/n_up]] higher and [[{base}/n_down]] lower in {a.get('group_b')}), from "
                     f"[[{base}/n_samples_b]] {a.get('group_b')} and [[{base}/n_samples_a]] {a.get('group_a')} samples"
                     + (f"; strongest: {', '.join(top)}" if top else "") + ".")
    return lines, tested


def composition_lines(store, calls):
    import pandas as pd
    lines = []
    for c in calls:
        a = sm.call_args(c["args"])
        base = f"scrna/composition/{a['contrast']}"
        t = store.get(f"{base}/table")
        if t is None or not t.path:
            lines.append(f"- Composition, {a.get('group_b')} vs {a.get('group_a')}: not tested.")
            continue
        df = pd.read_csv(Path(store.run_dir) / t.path).head(3)
        parts = []
        for ct in df["cell_type"].astype(str):
            tid = f"{base}/{clean_id_part(ct)}"
            parts.append(f"{ct} [[{tid}/mean_pct/{clean_id_part(a['group_b'])}]] vs "
                         f"[[{tid}/mean_pct/{clean_id_part(a['group_a'])}]] (FDR [[{tid}/fdr]])")
        lines.append(f"- Composition, {a.get('group_b')} vs {a.get('group_a')}, smallest p first: " + "; ".join(parts) + ".")
    return lines


def section(ws, changes):
    """revise.ADDED_SECTIONS: the "Added steps" section of a new version made with add_calls, from what the added
    steps stored (cited, so the report shows exactly the stored numbers). "" when no step was added."""
    calls = [x for c in changes if c.get("kind") == "add_calls" for x in c.get("calls") or []]
    if not calls:
        return ""
    ws.store.number("added/fdr_threshold", FDR, "", "FDR threshold of the added tests (BH)",
                    {"tool": "added_steps"})
    de = [c for c in calls if c["tool"] == "scrna_pseudobulk_de"]
    comp = [c for c in calls if c["tool"] == "scrna_composition"]
    lines, tested = de_lines(ws.store, de)
    lines += composition_lines(ws.store, comp)
    other = [c for c in calls if c["tool"] not in ("scrna_pseudobulk_de", "scrna_composition")]
    lines += [f"- {c.get('title') or c['tool']}: added (its results are in the analysis's stored values)." for c in other]
    note = ""
    if tested > 1:
        ws.store.number("added/n_tests", tested, "", "populations tested by the added steps", {"tool": "added_steps"})
        note = (" Each population is its own test, with the BH FDR controlled within it; across the "
                "[[added/n_tests]] populations tested, some calls are expected by chance, so treat single genes as "
                "exploratory until confirmed.")
    return ("\n\n## Added steps\n\nAdded to the analysis after its first report, at the scientist's request, without "
            "the model (the recorded steps run again, then these)." + note + "\n\n" + "\n".join(lines) + "\n")


def _register_with_revise():
    from . import revise
    if section not in revise.ADDED_SECTIONS:
        revise.ADDED_SECTIONS.append(section)
    return True


_register_with_revise()
