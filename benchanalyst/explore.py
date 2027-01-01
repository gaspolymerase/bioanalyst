"""Auto mode, as in Codex and Claude Code: the AI decides every kind of decision (whodecides: all "AI decides"), no
review checkpoint stops the run, and after answering the sheet's question the analysis explores what else the data
show, within a budget of model turns and minutes (settable: agent.explore_turns, agent.explore_minutes, or per run).

The exploration (explore(), run after the main analysis's report is accepted):
1. the assay's standard extended analyses run first, without the model, on the same workspace and recorded like any
   step (so the bench shows them, revise replays them and the methods name them):
   - scRNA: pseudobulk DE in every population with enough donors per group between the labelled conditions, the
     composition test when it was not run;
   - other assays: each reported per-sample value compared by every other recorded condition field (compare_groups);
2. the model gets what they stored (with the IDs to cite) and a few turns to look closer with the assay's tools, then
   writes the "Also found" section (also_found). The section is checked: every number a citation of a stored value,
   every bullet backed by one, "significant" only beside a cited FDR or p, the word exploratory. Refused twice, or with
   no model or no time left, the section is written from the stored results instead (fallback_section);
3. the report is finished again with the section appended ("Also found (exploratory)"), naming the multiple testing
   (each test family at BH FDR) and listing per-sample values far from the rest (robust z > 3.5) as worth a look,
   descriptive only. New findings the exploration raised are acknowledged as exploratory.

Batch runs, the CLI and the evaluation never explore: agent.analyze explores only when given after_run (the web's
Auto mode). Auto mode never adds packages (request_package needs the scientist's approval) and runs custom steps as
a batch run does (unreviewed, flagged).

    DEFAULT_BUDGET, budget(settings, turns=None, minutes=None) -> {"turns", "minutes"}
    auto_settings(settings) -> the settings of an Auto run (every "Confirm ... with me" off)
    plan(ws) -> [call]
    check_section(ws, text, tests=0) -> [problems]
    explore(ws, cfg, client, budget, event_log=None) -> {"calls", "via", "section", ...}
    after_run(budget, cfg, client, event_log=None) -> callable(ws, meta) -> meta  (agent.analyze's after_run)
"""

import json
import re
import time
from pathlib import Path

from . import added_steps as AS
from . import report as report_mod
from . import tools as T
from .artifacts import clean_id_part

DEFAULT_BUDGET = {"turns": 12, "minutes": 10.0}
MAX_DE = 14                     # populations tested in one exploration
MAX_COMPARE = 6
OUTLIER_Z = 3.5
SECTION = "Also found (exploratory)"
ALSO_FOUND = {"type": "function", "function": {
    "name": "also_found",
    "description": "Finish the exploration with the 'Also found' section (Markdown bullets). Every number must be a "
                   "citation [[artifact_id]] of a stored value; each bullet cites at least one; call something "
                   "significant only beside its cited FDR or p; say the results are exploratory. It is appended to "
                   "the report under 'Also found (exploratory)'.",
    "parameters": {"type": "object", "properties": {"section": {"type": "string"}}, "required": ["section"]}}}
SCRNA_TOOLS = ("scrna_pseudobulk_de", "scrna_composition", "scrna_subtypes", "list_artifacts", "compare_groups")
OTHER_TOOLS = ("compare_groups", "list_artifacts")

SYSTEM = """You are BioAnalyst in Auto mode. The analysis the experiment sheet asked for is finished and its report \
accepted. Now look for what else in this data is interesting, as a careful scientist would, within your budget: \
{turns} turns and about {minutes} minutes.

The assay's standard extended analyses have already run; what they stored is below, with the IDs to cite. You may \
call the tools offered to look closer at what stands out (a few calls; each result is stored), then call also_found \
once with a short Markdown section: 3 to 8 bullets on what is interesting.

Rules for the section:
- Every number is a citation [[artifact_id]] of a stored value; type no number yourself. Each bullet cites one.
- Call a result significant only when its cited FDR (or p for a single test) is below 0.05, and cite that FDR.
- Say plainly that these results are exploratory: they were not asked for, many tests were run, and some hits are \
expected by chance (multiple testing; the FDR is controlled within each test family, not across all of them).
- Never claim a cause, a mechanism, or a difference no stored test supports. A pattern without a test is described \
as descriptive only.
- Plain words a biologist uses; no tool names."""


# ------------------------------------------------------------------ settings
def budget(settings=None, turns=None, minutes=None):
    s = settings or {}
    t = turns if turns is not None else s.get("agent.explore_turns", DEFAULT_BUDGET["turns"])
    m = minutes if minutes is not None else s.get("agent.explore_minutes", DEFAULT_BUDGET["minutes"])
    try:
        t = max(0, min(60, int(t)))
    except (TypeError, ValueError):
        t = DEFAULT_BUDGET["turns"]
    try:
        m = max(0.5, min(120.0, float(m)))
    except (TypeError, ValueError):
        m = DEFAULT_BUDGET["minutes"]
    return {"turns": t, "minutes": m}


def auto_settings(settings):
    """Every "Confirm ... with me" switch off: the review checkpoints are the assisted mode of their decisions, and in
    Auto mode the AI decides them all (whodecides.LEGACY)."""
    from . import whodecides as wd
    out = dict(settings or {})
    for k in wd.LEGACY:
        out[k] = False
    return out


# ------------------------------------------------------------------ the standard extended analyses
def _reported_series(ws):
    """[(value_id with {sample}, label)] of per-sample values the run stored and reported (figures' series)."""
    try:
        from . import figspec
        ws.save_state()
        return [(c["key"], c["label"]) for c in figspec.catalog(ws.out_dir) if c.get("reported")]
    except Exception:  # noqa: BLE001 - no series: no generic comparisons
        return []


def plan(ws):
    """The assay's standard extended analyses for this workspace, as calls ({"tool", "args", "title", "why"})."""
    calls = []
    sc = ws.assays.get("scrna")
    if sc is not None and getattr(sc, "annotation", None):
        ctx = AS.context(ws)
        de, _ = AS.plan_de(ctx)
        calls += de[:MAX_DE]
        calls += AS.plan_composition(ctx)
        return calls
    tested = {(t.get("value_id"), t.get("group_field")) for t in _stats(ws)}
    fields = {}
    for s, c in (ws.conditions or {}).items():
        if s in (ws.excluded or {}):
            continue
        for k, v in (c or {}).items():
            if k not in ("subject", "sample", "animal", "donor", "replicate", "units", "pair", "control"):
                fields.setdefault(k, set()).add(str(v))
    fields = {k: v for k, v in fields.items() if 1 < len(v) < max(3, len(ws.conditions))}
    for vid, label in _reported_series(ws):
        for f, levels in sorted(fields.items()):
            if (vid, f) in tested or len(calls) >= MAX_COMPARE:
                continue
            name = clean_id_part(f"explore_{f}_{label}".lower())[:60]
            args = {"name": name, "value_id": vid, "group_field": f,
                    "design": "two_group" if len(levels) == 2 else "multi_group"}
            calls.append({"tool": "compare_groups", "args": args, "title": f"Compare {label} by {f}",
                          "why": f"Whether {label} differs between the {f} groups ({', '.join(sorted(levels))})."})
    return calls


def _stats(ws):
    out = []
    for a in ws.store.items.values():
        m = re.match(r"^stats/([^/]+)/test$", a.id)
        if m and a.kind == "text":
            prov = a.provenance or {}
            out.append({"name": m.group(1), "value_id": prov.get("value_id"), "group_field": prov.get("group_field")})
    return out


# ------------------------------------------------------------------ recording calls as steps
def _log(ws, **rec):
    rec["t"] = round(time.time(), 2)
    with open(ws.out_dir / "trajectory.jsonl", "a") as f:
        f.write(json.dumps(rec, default=str) + "\n")


def _call(ws, name, args, turn, content="", record=True):
    """Run one call as the agent would (the Decider when there is one), recorded in trajectory.jsonl as an assistant
    event and its tool event, so the bench, revise and the methods see it."""
    decider = getattr(ws, "decider", None)
    if decider is not None and name != "finish":
        decider.reason = content
        text, err = decider(name, args)
        extra = decider.take()
    else:
        text, err = T.execute(ws, name, args)
        extra = {}
    if record:
        _log(ws, event="assistant", turn=turn, content=content, explore=True, tool_calls=[
            {"id": f"x{turn}_{name}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args, default=str)}}])
        _log(ws, event="tool", turn=turn, name=name, is_error=err, result=text[:4000], explore=True,
             **({"actor": "ai"} if "actor" not in extra else {}), **extra)
    return text, err


# ------------------------------------------------------------------ what the battery stored, for the model
def _num(ws, aid):
    a = ws.store.get(aid)
    return a.value if a is not None and a.kind == "number" and a.value is not None else None


def _fmt(v):
    return report_mod.fmt_number(v, "") if v is not None else "n/a"


def results_text(ws, done):
    """The stored results of the calls that ran, as lines with the IDs to cite (and their values, so the model knows
    what stands out)."""
    import pandas as pd
    lines = []
    for c in done:
        a = AS.sm.call_args(c["args"])
        if c["tool"] == "scrna_pseudobulk_de":
            base = f"scrna/de/{a['contrast']}/{clean_id_part(a['cell_type'])}"
            st = ws.store.get(base + "/status")
            if st is None or st.value != "tested":
                lines.append(f"- DE in {a['cell_type']}: not tested ({st.value if st else 'no result'})")
                continue
            line = (f"- DE in {a['cell_type']}, {a['group_b']} vs {a['group_a']}: [[{base}/n_sig]] = "
                    f"{_fmt(_num(ws, base + '/n_sig'))} genes at FDR < 0.05 ([[{base}/n_up]] = "
                    f"{_fmt(_num(ws, base + '/n_up'))} up, [[{base}/n_down]] = {_fmt(_num(ws, base + '/n_down'))} down)")
            t = ws.store.get(base + "/table")
            if t is not None and t.path:
                df = pd.read_csv(ws.out_dir / t.path).head(4)
                tops = []
                for g in df["gene"].astype(str):
                    gid = f"{base}/{clean_id_part(g)}"
                    if ws.store.get(gid + "/fdr") is not None:
                        tops.append(f"{g}: log2FC [[{gid}/log2fc]] = {_fmt(_num(ws, gid + '/log2fc'))}, FDR "
                                    f"[[{gid}/fdr]] = {_fmt(_num(ws, gid + '/fdr'))}")
                if tops:
                    line += "; top genes: " + "; ".join(tops)
            lines.append(line)
        elif c["tool"] == "scrna_composition":
            base = f"scrna/composition/{a['contrast']}"
            t = ws.store.get(base + "/table")
            if t is None or not t.path:
                lines.append(f"- composition {a['group_b']} vs {a['group_a']}: not tested")
                continue
            df = pd.read_csv(ws.out_dir / t.path)
            parts = []
            for ct in df["cell_type"].astype(str).head(5):
                tid = f"{base}/{clean_id_part(ct)}"
                parts.append(f"{ct}: difference [[{tid}/diff_pct_points]] = {_fmt(_num(ws, tid + '/diff_pct_points'))}"
                             f" points, FDR [[{tid}/fdr]] = {_fmt(_num(ws, tid + '/fdr'))}")
            lines.append(f"- composition {a['group_b']} vs {a['group_a']} (smallest p first): " + "; ".join(parts))
        elif c["tool"] == "compare_groups":
            n = a["name"]
            lines.append(f"- {c['title']}: test [[stats/{n}/test]], p [[stats/{n}/p]] = {_fmt(_num(ws, f'stats/{n}/p'))}")
    return "\n".join(lines)


def outliers(ws, series=None):
    """Per-sample values far from the rest of their series (robust z = |x - median| / (1.4826 MAD) > OUTLIER_Z):
    [(value artifact id, series label, sample, z)]. Descriptive: no test."""
    import numpy as np
    out = []
    for vid, label in (series if series is not None else _reported_series(ws)):
        vals = {}
        for s in ws.conditions or {}:
            v = _num(ws, vid.replace("{sample}", clean_id_part(s)))
            if v is not None and s not in (ws.excluded or {}):
                vals[s] = float(v)
        if len(vals) < 5:
            continue
        x = np.array(list(vals.values()))
        med = float(np.median(x))
        mad = float(np.median(np.abs(x - med))) * 1.4826
        if mad <= 0:
            continue
        for s, v in vals.items():
            z = abs(v - med) / mad
            if z > OUTLIER_Z:
                out.append((vid.replace("{sample}", clean_id_part(s)), label, s, round(z, 1)))
    return out[:6]


# ------------------------------------------------------------------ the section
SIG = re.compile(r"\bsignifican\w*", re.I)


def check_section(ws, text, tests=0):
    """Problems with an 'Also found' section, in words the model can act on ([] when it is fine)."""
    probs = []
    t = (text or "").strip()
    if not t:
        return ["the section is empty"]
    chk = report_mod.check(t, ws.store, getattr(ws, "sheet_text", ""), ())
    if chk["missing"]:
        probs.append("these citations are not stored values: " + ", ".join(chk["missing"][:8]))
    hand = [u["text"] for u in chk["unsupported"]] + [m["text"] for m in chk["matched"]]
    if hand:
        probs.append("type no number yourself; cite the stored value instead of: " + ", ".join(hand[:8]))
    bullets = [b for b in re.split(r"\n\s*(?:[-*]|\d+\.)\s+|\n\n", "\n" + t) if b.strip()]
    bare = [b.strip()[:60] for b in bullets if not report_mod.CITE_RE.search(b) and re.search(r"[A-Za-z]{4}", b)
            and not re.search(r"\bexploratory\b|multiple test", b, re.I)]
    if bare:
        probs.append("each bullet must cite a stored value; these cite none: " + " | ".join(bare[:4]))
    for b in bullets:
        if SIG.search(b) and not re.search(r"\[\[[^\]]*/(fdr|p|p_adj)\]\]", b):
            probs.append(f"'significant' without a cited FDR or p: {b.strip()[:80]}")
            break
    if not re.search(r"\bexploratory\b", t, re.I):
        probs.append("say that these results are exploratory")
    return probs


def fallback_section(ws, done, outl=()):
    """The section written from the stored results (no model, or the model's was refused)."""
    de = [c for c in done if c["tool"] == "scrna_pseudobulk_de"]
    comp = [c for c in done if c["tool"] == "scrna_composition"]
    lines, _ = AS.de_lines(ws.store, de, prefix="explore")
    lines += AS.composition_lines(ws.store, comp)
    for c in done:
        if c["tool"] == "compare_groups":
            n = c["args"]["name"]
            if ws.store.get(f"stats/{n}/p") is not None:
                lines.append(f"- {c['title']}: [[stats/{n}/test]], p [[stats/{n}/p]].")
    lines += [f"- {label} in {s}: [[{aid}]], far from the other samples (descriptive only; no test)."
              for aid, label, s, z in outl]
    if not lines:
        return ""
    return "\n".join(lines)


def _raw_report(run_dir):
    tp = Path(run_dir) / "trajectory.jsonl"
    pending, raw = [], None
    for line in tp.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") == "assistant":
            pending = [c["function"]["arguments"] for c in (e.get("tool_calls") or [])
                       if c.get("function", {}).get("name") == "finish"]
        elif e.get("event") == "tool" and e.get("name") == "finish":
            args = pending.pop(0) if pending else None
            if args is not None and not e.get("is_error"):
                try:
                    raw = json.loads(args).get("report")
                except (json.JSONDecodeError, AttributeError):
                    pass
    return raw


def _intro(ws, n_tests):
    if n_tests > 1:
        ws.store.number("explore/n_tests", n_tests, "", "tests run while exploring", {"tool": "explore"})
    ws.store.number("explore/fdr_threshold", AS.FDR, "", "FDR threshold of the exploratory tests (BH)",
                    {"tool": "explore"})
    return ("_Auto mode: after the question above was answered, the analysis explored the data on its own. These "
            "results were not asked for and are exploratory"
            + (": [[explore/n_tests]] tests were run, the FDR is controlled within each family of tests (BH), not "
               "across them, so some hits are expected by chance (multiple testing)." if n_tests > 1 else ".")
            + " Every number is a stored value of this analysis; nothing here is a confirmed finding._\n\n")


# ------------------------------------------------------------------ the exploration
def explore(ws, cfg, client, budget_, event_log=None):
    """Run the exploration on a finished workspace (see the module docstring). Returns what it did."""
    t0 = time.monotonic()
    deadline = t0 + 60 * float(budget_["minutes"])
    turn0 = _last_turn(ws) + 1
    before = {ws.findings.key(f) for f in ws.findings.items}
    out = {"budget": budget_, "calls": [], "via": None, "turns": 0, "refused": [], "skipped": []}
    if event_log:
        event_log("explore_started", turns=budget_["turns"], minutes=budget_["minutes"])
    done = []
    for i, c in enumerate(plan(ws)):
        if time.monotonic() > deadline:
            out["skipped"].append(c["title"])
            continue
        text, err = _call(ws, c["tool"], c["args"], turn0 + i, content=f"Exploring: {c['why']}")
        out["calls"].append({"tool": c["tool"], "args": c["args"], "title": c["title"], "ok": not err})
        if not err:
            done.append(c)
    turn = turn0 + len(out["calls"])
    section, n_model_calls = None, 0
    if client is not None and budget_["turns"] > 0 and time.monotonic() < deadline:
        section, n_model_calls, turn = _model_loop(ws, cfg, client, budget_, deadline, done, turn, out)
    n_tests = sum(1 for c in out["calls"] if c["ok"] and c["tool"] in ("scrna_pseudobulk_de", "scrna_composition",
                                                                       "compare_groups")) + n_model_calls
    outl = outliers(ws) if ws.assays.get("scrna") is None else []
    if section is None:
        section = fallback_section(ws, done, outl)
        out["via"] = "stored results"
    elif outl:
        section += "\n" + "\n".join(f"- {label} in {s}: [[{aid}]], far from the other samples (descriptive only; no "
                                    "test)." for aid, label, s, z in outl)
    out["outliers"] = [{"id": a, "sample": s, "z": z} for a, _, s, z in outl]
    # new findings the exploration raised are acknowledged as exploratory (the report was already accepted)
    if "no_verifier" not in getattr(ws, "ablate", set()):
        try:
            from . import verifier
            verifier.verify(ws)
        except Exception:  # noqa: BLE001 - the checks run again at finish
            pass
    for f in list(ws.findings.items):
        k = ws.findings.key(f)
        if k not in before and f.severity in ("warn", "block") and k not in ws.findings.acknowledged:
            ws.findings.acknowledged[k] = "raised by the exploratory analysis (Auto mode); see Also found"
    if section:
        out["section"] = section
        out["written"] = _write(ws, section, n_tests, turn)
    ws.save_state()
    out["wall_s"] = round(time.monotonic() - t0, 1)
    if event_log:
        event_log("explore_finished", calls=len(out["calls"]), via=out["via"], wall_s=out["wall_s"])
    return out


def _last_turn(ws):
    n = 0
    tp = ws.out_dir / "trajectory.jsonl"
    if tp.exists():
        for line in tp.read_text().splitlines():
            try:
                n = max(n, int(json.loads(line).get("turn") or 0))
            except (json.JSONDecodeError, ValueError, TypeError):
                pass
    return n


def _model_loop(ws, cfg, client, budget_, deadline, done, turn, out):
    from .agent import cap_result, compact
    tools = SCRNA_TOOLS if ws.assays.get("scrna") is not None else OTHER_TOOLS
    schemas = [T.TOOLS[n]["schema"] for n in tools if n in T.TOOLS] + [ALSO_FOUND]
    question = (getattr(ws, "sheet_text", "") or "")[:1500]
    user = ("The experiment sheet:\n" + question + "\n\nWhat the standard extended analyses stored (cite these IDs):\n"
            + (results_text(ws, done) or "(nothing could be run)")
            + "\n\nLook closer if something stands out, then call also_found.")
    messages = [{"role": "system", "content": SYSTEM.format(turns=budget_["turns"], minutes=round(budget_["minutes"]))},
                {"role": "user", "content": user}]
    refusals, extra_tests = 0, 0
    for k in range(budget_["turns"]):
        if time.monotonic() > deadline:
            break
        out["turns"] += 1
        kw = {}
        if getattr(cfg, "provider", "local") == "local" and getattr(cfg, "seed", None) is not None:
            kw["seed"] = cfg.seed
        try:
            resp = client.chat.completions.create(model=cfg.model, messages=compact(messages, cfg), tools=schemas,
                                                  temperature=cfg.temperature,
                                                  max_tokens=min(cfg.max_tokens, 8192), **kw)
        except Exception as e:  # noqa: BLE001 - the model failing ends the exploration; the fallback writes it
            out["error"] = f"{type(e).__name__}: {e}"[:300]
            break
        msg = resp.choices[0].message
        calls = msg.tool_calls or []
        assistant = {"role": "assistant", "content": msg.content or ""}
        if calls:
            assistant["tool_calls"] = [{"id": c.id, "type": "function", "function": {
                "name": c.function.name, "arguments": c.function.arguments}} for c in calls]
        messages.append(assistant)
        if not calls:
            messages.append({"role": "user", "content": "Call a tool, or call also_found with the section now."})
            continue
        for c in calls:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError as e:
                messages.append({"role": "tool", "tool_call_id": c.id, "content": f"error: arguments are not JSON ({e})"})
                continue
            if c.function.name == "also_found":
                sec = str(args.get("section") or "")
                probs = check_section(ws, sec)
                _log(ws, event="explore_section", turn=turn, accepted=not probs, problems=probs, section=sec[:6000])
                if not probs:
                    out["via"] = "model"
                    return sec.strip(), extra_tests, turn + 1
                refusals += 1
                out["refused"].append(probs)
                if refusals >= 2:
                    return None, extra_tests, turn + 1
                messages.append({"role": "tool", "tool_call_id": c.id,
                                 "content": "error: the section is not accepted yet; fix all of these and call "
                                            "also_found again: " + "; ".join(probs)})
                continue
            if c.function.name not in tools:
                messages.append({"role": "tool", "tool_call_id": c.id,
                                 "content": f"error: only these tools are offered now: {', '.join(tools)}, also_found"})
                continue
            text, err = _call(ws, c.function.name, args, turn, content=msg.content or "")
            turn += 1
            if not err and c.function.name in ("scrna_pseudobulk_de", "scrna_composition", "compare_groups"):
                extra_tests += 1
                out["calls"].append({"tool": c.function.name, "args": args, "title": AS._title(c.function.name, args),
                                     "ok": True, "by": "model"})
            messages.append({"role": "tool", "tool_call_id": c.id, "content": cap_result(text, cfg)})
    return None, extra_tests, turn


def _write(ws, section, n_tests, turn):
    """The report finished again with the section appended (so its citations render and the raw report holds it);
    written into report.md directly if finish refuses. Returns how it was written."""
    raw = _raw_report(ws.out_dir) or ""
    body = re.sub(r"\n## Also found \(exploratory\)[\s\S]*$", "", raw).rstrip()
    text = f"{body}\n\n## {SECTION}\n\n{_intro(ws, n_tests)}{section.strip()}\n"
    res, err = _call(ws, "finish", {"report": text}, turn, content="The exploration is written up.")
    if not err:
        return "finish"
    rendered, _ = report_mod.render(f"## {SECTION}\n\n{_intro(ws, n_tests)}{section.strip()}\n", ws.store)
    rep = ws.out_dir / "report.md"
    cur = rep.read_text() if rep.exists() else ""
    at = cur.find("\n## Data-quality findings")
    rep.write_text((cur[:at] + "\n\n" + rendered + cur[at:]) if at >= 0 else (cur + "\n\n" + rendered))
    return f"appended (finish refused: {res[:160]})"


def model_client(cfg):
    """The client the run's own agent uses (agent.Agent): the provider's, else the local model's."""
    if getattr(cfg, "provider", "local") in ("claude", "codex"):
        from .providers import client_for
        return client_for(cfg)
    from openai import OpenAI

    from .agent import check_local
    if not cfg.allow_remote:
        check_local(cfg.base_url)
    return OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, max_retries=3, timeout=cfg.request_timeout_s)


def after_run(budget_, cfg, client, event_log=None):
    """agent.analyze's after_run for an Auto run: explore, then rewrite meta.json and the environment record."""
    def run(ws, meta):
        try:
            cl = client
            if cl is None:
                try:
                    cl = model_client(cfg)
                except Exception:  # noqa: BLE001 - no model to ask: the section is written from the stored results
                    cl = None
            try:
                got = explore(ws, cfg, cl, budget_, event_log=event_log)
            finally:
                getattr(cl, "end", lambda: None)()      # Claude Code or Codex: no CLI turn left waiting
        except Exception as e:  # noqa: BLE001 - the answered question stands; the exploration says what stopped it
            got = {"error": f"{type(e).__name__}: {e}"[:300], "budget": budget_}
        meta = {**meta, "run_mode": "auto", "explore": {k: v for k, v in got.items() if k != "section"}}
        if ws.finished_report is not None:
            meta["report"] = ws.finished_report
        from . import environment as env_mod
        meta["environment"] = env_mod.write_run_record(ws) or meta.get("environment")
        (ws.out_dir / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
        return meta
    return run
