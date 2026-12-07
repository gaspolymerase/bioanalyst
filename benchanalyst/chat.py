"""Chat over the lab knowledge base: questions across experiments, answered from stored results.

The chatbot sees only knowledge-base tools. Its answer must cite results as
[[kb:<experiment>/<artifact>]]; the citation checker renders them and rejects
numbers that match nothing the chatbot looked up. It points out conflicts
between experiments, and it can start a new analysis when the host (web UI,
CLI) provides a way to run one.
"""

import json
import time

from . import report as report_mod
from .agent import AgentConfig, check_local
from .kb import KB, KBStoreView

SYSTEM = """\
You answer questions about a lab's experiments from its knowledge base of computed results.
Use the tools to find results; never answer from memory or invent a number. Every number in
your answer is a citation [[kb:...]] copied from a tool result (it is replaced by the stored
value). Say which experiment, samples and conditions each result comes from. If results
disagree (kb_conflicts, or values you see), say so plainly. If the knowledge base has nothing
on the question, say that, and suggest the analysis that would answer it. Finish by calling
answer.
"""

MAX_RESULT_CHARS = 10000


def _rows(rows, limit=60):
    return [{"cite": r["cite"], "value": r["value"], "unit": r["unit"], "measure": r["measure"],
             "entity": r["target_label"], "phenotype": r["phenotype"], "sample": r["sample"],
             "conditions": r["conditions"], "experiment": r["exp_id"], "label": r["label"]}
            for r in rows[:limit]]


class LabChat:
    def __init__(self, kb: KB, cfg: AgentConfig | None = None, client=None, start_analysis=None, scope_exp=None):
        self.kb, self.cfg = kb, cfg or AgentConfig()
        if client is None:
            if not self.cfg.allow_remote:
                check_local(self.cfg.base_url)
            from openai import OpenAI
            client = OpenAI(base_url=self.cfg.base_url, api_key=self.cfg.api_key, max_retries=3,
                            timeout=self.cfg.request_timeout_s)
        self.client = client
        self.start_analysis = start_analysis
        self.scope_exp = scope_exp
        self.history = []          # (question, rendered answer) of earlier turns
        self.seen = {}             # cite -> row, everything the chatbot has looked up

    # ------------------------------------------------------------- tools
    def schemas(self):
        def f(name, desc, props=None, req=()):
            return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
                "type": "object", "properties": props or {}, "required": list(req)}}}
        out = [
            f("kb_overview", "Experiments in the knowledge base, the entities measured, and condition fields."),
            f("kb_search", "Find stored results. entity: a marker, gene, cell type or analyte (matched to "
                           "standard IDs); measure: percent_of_parent, concentration, difference, p, ...; "
                           "conditions: {field: value}.",
              {"entity": {"type": "string"}, "measure": {"type": "string"}, "assay": {"type": "string"},
               "conditions": {"type": "object"}, "text": {"type": "string"}, "experiment": {"type": "string"}}),
            f("kb_compare", "Values of one entity across experiments, grouped by a condition field.",
              {"entity": {"type": "string"}, "measure": {"type": "string"}, "by": {"type": "string"}}, ["entity"]),
            f("kb_conflicts", "Results that disagree across experiments."),
            f("kb_experiment", "One experiment: sheet, samples and conditions, data-quality findings, report.",
              {"experiment": {"type": "string"}}, ["experiment"]),
            f("answer", "Give the final answer (Markdown) with [[kb:...]] citations.",
              {"text": {"type": "string"}}, ["text"]),
        ]
        if self.start_analysis:
            out.append(f("start_analysis", "Start a new analysis of a data directory the scientist named.",
                         {"data_dir": {"type": "string"}, "note": {"type": "string"}}, ["data_dir"]))
        return out

    def _remember(self, rows):
        for r in rows:
            self.seen[r["cite"]] = r

    def call(self, name, args):
        kb = self.kb
        if name == "kb_overview":
            return kb.overview()
        if name == "kb_search":
            rows = kb.search(entity=args.get("entity"), measure=args.get("measure"), assay=args.get("assay"),
                             conditions=args.get("conditions"), text=args.get("text"),
                             exp_id=args.get("experiment") or self.scope_exp)
            self._remember(rows)
            return {"n": len(rows), "results": _rows(rows)}
        if name == "kb_compare":
            out = kb.compare(args["entity"], args.get("measure"), args.get("by"))
            for g in out:
                self._remember([kb.get(c) for c in g["cites"] if kb.get(c)])
            return out
        if name == "kb_conflicts":
            out = kb.conflicts()
            for c in out:
                self._remember([kb.get(x) for x in c["cites"] if kb.get(x)])
            return out
        if name == "kb_experiment":
            e = kb.experiment(args["experiment"])
            if not e:
                raise ValueError(f"no experiment {args['experiment']!r}; see kb_overview")
            e["report"] = (e.get("report") or "")[:4000]
            e["sheet"] = (e.get("sheet") or "")[:3000]
            return e
        if name == "start_analysis":
            return self.start_analysis(args["data_dir"], args.get("note", ""))
        raise ValueError(f"no tool {name}")

    # -------------------------------------------------------------- loop
    def ask(self, question, max_turns=16):
        msgs = [{"role": "system", "content": SYSTEM}]
        for q, a in self.history[-4:]:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        scope = f"\n(Scope: experiment {self.scope_exp} only.)" if self.scope_exp else ""
        msgs.append({"role": "user", "content": question + scope})
        attempts, t0 = 0, time.monotonic()
        for _ in range(max_turns):
            r = self.client.chat.completions.create(model=self.cfg.model, messages=msgs, tools=self.schemas(),
                                                    temperature=self.cfg.temperature,
                                                    max_tokens=self.cfg.max_tokens)
            m = r.choices[0].message
            calls = m.tool_calls or []
            entry = {"role": "assistant", "content": m.content or ""}
            if calls:
                entry["tool_calls"] = [{"id": c.id, "type": "function", "function": {
                    "name": c.function.name, "arguments": c.function.arguments}} for c in calls]
            msgs.append(entry)
            if not calls:
                msgs.append({"role": "user", "content": "Use the tools, then call answer."})
                continue
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                    if c.function.name == "answer":
                        attempts += 1
                        ok, out = self._check(args.get("text", ""), attempts)
                        if ok:
                            self.history.append((question, out["answer"]))
                            return {**out, "wall_s": round(time.monotonic() - t0, 1)}
                        res = out["error"]
                    else:
                        res = json.dumps(self.call(c.function.name, args), default=str)
                except Exception as e:  # noqa: BLE001 - tool errors go back to the model
                    res = f"error: {e}"
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": res[:MAX_RESULT_CHARS]})
        return {"answer": "I could not finish answering within the turn limit.", "citations": [],
                "unverified": [], "finished": False}

    def _check(self, text, attempts):
        view = KBStoreView(self.kb, self.seen.values())
        chk = report_mod.check(text, view)
        if (chk["missing"] or chk["unsupported"]) and attempts <= 2:
            return False, {"error": "answer rejected: " + json.dumps(
                {"citations_not_found": chk["missing"], "numbers_without_a_looked_up_result": chk["unsupported"]})
                + ". Cite results as [[kb:...]] from tool output, or remove the numbers."}
        rendered, _ = report_mod.render(text, view)
        if chk["unsupported"]:
            rendered += "\n\n*Unverified numbers:* " + ", ".join(u["text"] for u in chk["unsupported"])
        cites = [{"cite": c, **({k: self.seen[c][k] for k in ("exp_id", "sample", "label")} if c in self.seen else {})}
                 for c in chk["cited"]]
        return True, {"answer": rendered, "citations": cites, "unverified": chk["unsupported"], "finished": True}
