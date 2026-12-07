"""The composer's words, on every stage: a question is answered by the model from what the stage shows, a change goes
to the stage's own proposal flow, a command is done by the app. web_ask.py serves it; this module has no web code.

Routing (route_rules, route_messages, parse_route): each message is a question, a change, a command (run, stop, go to
a stage), or a mix of a question with a change or command. A small fast model call sorts it (thinking off, a few
tokens); without a model answering, simple rules do: a command is a whole short message ("stop", "go to results"),
each sentence of the rest is a question (a question word or a question mark) or a change (the stage's own reader
accepts it, e.g. "m3 and m4 are WT" on Labels, or it starts with a change verb).

Answering (answer_messages, split_suggestion): the model gets the stage's context (web_ask builds it: the sheet, the
assay, the files, the labels, the run's steps, findings, stored values, report and methods, the selected step) and
the conversation so far on this stage, and answers in a few sentences. When the question needs a computation not done
yet, its last line offers one: "SUGGEST <kind>: <words>", sent by one click through an existing path (a labels
proposal, a bench suggestion, a steering message, a change request, or the start sheet's question).

The core rule (check_numbers, scrub): every number in an answer is a cited stored value ([[artifact_id]], rendered as
the report's clickable citations) or appears in what the model was given (the context, the question, the
conversation). An answer that breaks it is sent back once with what was wrong; numbers still unsupported after that
are taken out and marked, never shown.
"""

import json
import math
import re

from . import report as report_mod

STAGES = {"raw": "Raw data", "label": "Labels", "labeling": "Labels", "analysis": "Analysis", "results": "Results",
          "figures": "Figures", "start": "the start sheet", "overview": "the experiment page"}
KINDS = ("question", "change", "command", "mix", "answer")
ACTIONS = ("run", "stop", "go")
GO_STAGES = {"raw": "raw", "raw data": "raw", "files": "raw", "data": "raw", "label": "label", "labels": "label",
             "labeling": "label", "labelling": "label", "analysis": "analysis", "bench": "analysis", "steps": "analysis",
             "result": "results", "results": "results", "report": "results", "figure": "figures", "figures": "figures"}
UNVERIFIED = "⟦?⟧"          # stands where a number was taken out; the HTML shows a marked "not verified"

# ------------------------------------------------------------------ routing: rules
QUESTION_START = re.compile(r"^\s*(why|what|which|how|is|are|was|were|does|do|did|can|could|would|should|where|when|"
                            r"who|whom|whose|explain|tell me|describe|summari[sz]e|compare|any|has|have|will|shall|"
                            r"is there|are there|i wonder|wondering|help me understand)\b", re.I)
POLITE_CHANGE = re.compile(r"^\s*(can|could|would|will) you\s+(please\s+)?(set|change|make|mark|move|exclude|remove|use|"
                           r"switch|rename|add|label|relabel|assign|put|lower|raise|increase|decrease|redo|re-?run|"
                           r"recolou?r|apply|fix|correct|drop)\b", re.I)
CHANGE_START = re.compile(r"^\s*(please\s+)?(make|draw|plot|add|change|set|use|switch|exclude|remove|move|label|relabel|"
                          r"recolou?r|show|put|rename|redo|re-?run|split|merge|gate|turn|try|apply|lower|raise|increase|"
                          r"decrease|compute|calculate|report|give|create|mark|assign|drop|keep|fix|correct|swap|"
                          r"treat|call|group|run|only|instead|also|don't|do not|ignore|skip|include)\b", re.I)
STOP_CMD = re.compile(r"^\s*(please\s+)?(stop|cancel|halt|abort)(\s+(it|this|that|now|the (analysis|run|agent)|"
                      r"working|analy[sz]ing))*\s*(now|please)?\s*[.!]*\s*$", re.I)
GO_CMD = re.compile(r"^\s*(please\s+)?(go|switch|take me|jump|open|show me|move)\s+(back\s+)?(to\s+)?(the\s+)?"
                    r"(?P<stage>raw data|raw|files|data|labels?|labell?ing|analysis|bench|steps|results?|report|"
                    r"figures?)(\s+(stage|page|tab|step))?\s*[.!]*\s*$", re.I)
RUN_CMD = re.compile(r"^\s*(please\s+)?(run|start|re-?run|go ahead|continue|proceed|confirm|carry on)(\s+(it|this|the "
                     r"analysis|the labels|them|now|again|with (these|the new) labels|please))*\s*[.!]*\s*$", re.I)
SENTENCE = re.compile(r"(?<=[?.!;])\s+|\n+")


def _command(text):
    t = text.strip()
    if STOP_CMD.match(t):
        return {"action": "stop", "stage": None}
    m = GO_CMD.match(t)
    if m:
        return {"action": "go", "stage": GO_STAGES.get(m.group("stage").lower())}
    if RUN_CMD.match(t):
        return {"action": "run", "stage": None}
    return None


def is_question(s):
    s = s.strip()
    if POLITE_CHANGE.match(s):
        return False
    return bool(QUESTION_START.match(s) or s.endswith("?"))


def answers_options(text, options):
    t = (text or "").strip().lower().rstrip(".!")
    return any(t == str(o).strip().lower().rstrip(".!") for o in options or ())


def route_rules(text, stage="", flags=None, change_reader=None):
    """The route without a model. change_reader(sentence) -> True when the stage's own reader takes it as a change
    (Labels' patterns, the bench's goals). While the agent waits for an answer (flags["asking"]), whatever is not a
    question or a command is the answer."""
    text = (text or "").strip()
    asking = (flags or {}).get("asking")
    if asking and (answers_options(text, asking.get("options")) or not (is_question(text) or _command(text))):
        return {"kind": "answer", "question": "", "change": "", "command": None, "answer": text, "via": "rules"}
    cmd = _command(text)
    if cmd and cmd["action"] in ACTIONS and (cmd["action"] != "go" or cmd["stage"]):
        return {"kind": "command", "question": "", "change": "", "command": cmd, "via": "rules"}
    qs, cs = [], []
    for s in [x.strip() for x in SENTENCE.split(text) if x and x.strip()]:
        if is_question(s):
            qs.append(s)
            continue
        took = False
        if change_reader is not None:
            try:
                took = bool(change_reader(s))
            except Exception:  # noqa: BLE001 - a reader that cannot read it: not a change by that reader
                took = False
        if took or POLITE_CHANGE.match(s) or CHANGE_START.match(s):
            cs.append(s)
        else:
            qs.append(s)          # a statement that changes nothing ("the m3 sample looks odd") is discussed
    if qs and cs:
        return {"kind": "mix", "question": " ".join(qs), "change": " ".join(cs), "command": None, "via": "rules"}
    if cs:
        return {"kind": "change", "question": "", "change": text, "command": None, "via": "rules"}
    return {"kind": "question", "question": text, "change": "", "command": None, "via": "rules"}


# ------------------------------------------------------------------ routing: the model
def state_words(flags):
    f = flags or {}
    out = []
    if f.get("setup"):
        out.append("files were chosen and no analysis has started yet")
    elif f.get("experiment"):
        out.append("an experiment folder of the lab; an analysis starts from the page's Analyze form")
    elif f.get("live"):
        out.append("the analysis is running" + (" and the scientist can message the agent" if f.get("steerable")
                                                else ""))
    elif f.get("finished"):
        out.append("the analysis has finished")
    if f.get("asking"):
        out.append(f"the agent asked the scientist: {json.dumps(f['asking'].get('question') or '')}"
                   + (f" (options: {'; '.join(map(str, f['asking'].get('options') or []))})"
                      if f["asking"].get("options") else ""))
    if f.get("checkpoint") == "labels_sheet":
        out.append("the sample labels wait for the scientist to confirm them")
    elif f.get("checkpoint") == "plan":
        out.append("the analysis plan waits for the scientist to confirm it")
    return "; ".join(out)


def route_messages(text, stage, flags=None):
    where = STAGES.get(stage, stage or "an analysis")
    st = state_words(flags)
    sys = (
        "You sort one message a bench scientist typed into the chat box of a lab-analysis app. Reply with JSON only.\n"
        "Kinds:\n"
        "- question: asks for information, an explanation, an opinion or advice, or discusses the experiment or the "
        "data; nothing should change;\n"
        "- change: asks to change something: the sample labels or groups, a step's parameters, the analysis, the "
        "figures, or tells the running agent what to do differently;\n"
        "- command: asks the app itself to act: run (start, re-run, confirm and go on), stop (stop the running "
        "analysis), go (open a stage: raw, label, analysis, results or figures);\n"
        "- mix: a question together with a change or a command.\n"
        + ("- answer: answers the question the agent asked (see the state); a question back about the data is a "
           "question, not an answer.\n" if (flags or {}).get("asking") else "")
        + 'Form: {"kind": "question|change|command|mix' + ('|answer' if (flags or {}).get("asking") else '')
        + '", "question": "<the question part, or empty>", '
        '"change": "<the change part, or empty>", "command": {"action": "run|stop|go", "stage": "<for go>"} or null}')
    user = f"Stage: {where}." + (f" State: {st}." if st else "") + f"\nMessage: {json.dumps(text.strip()[:1500])}"
    return [{"role": "system", "content": sys}, {"role": "user", "content": user}]


def _json_object(content):
    from .bench_suggest import parse
    t = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S)
    return parse(t)


def parse_route(content, text):
    """The model's route, checked; None when it is not usable (the rules decide then)."""
    d = _json_object(content)
    kind = str(d.get("kind") or "").strip().lower()
    if kind not in KINDS:
        return None
    q = str(d.get("question") or "").strip()
    c = str(d.get("change") or "").strip()
    cmd = d.get("command") if isinstance(d.get("command"), dict) else None
    if cmd is not None:
        action = str(cmd.get("action") or "").strip().lower()
        stage = GO_STAGES.get(str(cmd.get("stage") or "").strip().lower())
        cmd = {"action": action, "stage": stage} if action in ACTIONS and (action != "go" or stage) else None
    if kind == "answer":
        return {"kind": "answer", "question": "", "change": "", "command": None, "answer": text, "via": "model"}
    if kind == "question":
        return {"kind": "question", "question": q or text, "change": "", "command": None, "via": "model"}
    if kind == "change":
        return {"kind": "change", "question": "", "change": c or text, "command": None, "via": "model"}
    if kind == "command":
        if cmd is None:
            return None
        return {"kind": "command", "question": "", "change": "", "command": cmd, "via": "model"}
    if not q and not (c or cmd):
        return None
    if not q:
        return {"kind": "command" if cmd and not c else "change", "question": "", "change": c if c else "",
                "command": cmd if not c else None, "via": "model"} if (cmd or c) else None
    if not c and not cmd:
        return {"kind": "question", "question": q, "change": "", "command": None, "via": "model"}
    return {"kind": "mix", "question": q, "change": c, "command": cmd, "via": "model"}


# ------------------------------------------------------------------ the context
def clip(s, n):
    s = str(s or "").strip()
    return s if len(s) <= n else s[: max(0, n - 30)].rstrip() + f" [... {len(s) - n + 30} characters left out]"


def section(title, body, cap=4000):
    body = clip(body, cap)
    return f"## {title}\n{body}" if body else ""


def context_text(sections, cap=36000):
    out, n = [], 0
    for s in sections:
        if not s:
            continue
        if n + len(s) > cap:
            s = clip(s, max(0, cap - n))
            if len(s) < 200:
                break
        out.append(s)
        n += len(s) + 2
    return "\n\n".join(out)


def fmt_value(v, unit=""):
    from .artifacts import fmt_number
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float) and not math.isfinite(v):
            return "n/a"
        return fmt_number(v, unit)
    return str(v)


def values_text(store, question="", cited=(), cap_items=160):
    """Stored values as the model reads them: '[[id]] label: value unit', the report's citations and the values whose
    id or label share words with the question first."""
    items = list(getattr(store, "items", {}).values())
    if not items:
        return ""
    words = {w for w in re.findall(r"[a-z0-9]{2,}", (question or "").lower()) if w not in _STOP}
    cited = set(cited)

    def score(a):
        hay = f"{a.id} {a.label}".lower()
        return (a.id in cited) * 4 + sum(1 for w in words if w in hay) + (a.kind == "number") * 0.5
    items.sort(key=lambda a: -score(a))
    lines = []
    for a in items[:cap_items]:
        if a.kind == "number":
            lines.append(f"[[{a.id}]] {a.label or ''}: {fmt_value(a.value, a.unit)}".replace("  ", " "))
        elif a.kind == "text":
            lines.append(f"[[{a.id}]] {a.label or ''}: {clip(a.value, 160)}")
        else:
            lines.append(f"[[{a.id}]] {a.kind}: {a.label or a.id}")
    more = len(items) - cap_items
    return "\n".join(lines) + (f"\n({more} more stored values not listed)" if more > 0 else "")


_STOP = {"the", "and", "for", "are", "was", "were", "what", "why", "how", "this", "that", "with", "from", "does", "did",
         "is", "in", "of", "to", "it", "on", "be", "do", "a", "an", "or", "my", "me", "we", "our", "there", "which"}


# ------------------------------------------------------------------ answering
def suggest_kinds(stage, flags):
    f = flags or {}
    k = {}
    if f.get("setup"):
        k["start"] = ("the question the analysis should answer first, sent to the start sheet (e.g. \"Does the "
                      "knockout change the share of T cells?\")")
    if stage in ("label", "labeling") and f.get("labels") in ("checkpoint", "edit"):
        k["labels"] = "a correction of the sample labels in words (e.g. \"m3 and m4 are KO\")"
    if stage == "analysis" and f.get("bench"):
        k["bench"] = "what to change in a step, in words (e.g. \"the events look too many\")"
    if f.get("steerable"):
        k["steer"] = ("a message to the agent while it works (e.g. \"also report the CD4 to CD8 ratio for each "
                      "sample\")")
    if f.get("finished") and not f.get("live") and not (stage == "analysis" and f.get("bench")):
        k["change"] = ("a change request for the analysis, done as a new version (e.g. \"add a step that computes "
                       "the ratio of KO to WT\")")
    return k


SYSTEM = """You are BenchAnalyst's assistant, beside a bench scientist who is looking at their data in the app, on \
the {stage} stage{state}. Answer their message from the context below (the experiment sheet, the files, the labels, \
the analysis's steps, findings, stored values and report: whatever this stage shows). Answer in a few short \
sentences or a short list, in bench words a biologist uses, never code names. Discuss the experiment freely, but \
say plainly when the context does not show something.

Numbers: every number you write must be either a stored value, written as its citation [[artifact_id]] exactly as \
listed under "Stored values" (the app shows the value and makes it clickable), or a number that appears as such in \
the context or in the scientist's words (a sample count, a column of the sheet). Never compute, estimate, round or \
invent a number, and never write a value next to its citation.
{suggest}"""

SUGGEST_HELP = """
If the answer needs a computation or a change that is not done yet, say so, then end with exactly one line
SUGGEST <kind>: <the words the app should send>
with <kind> one of:
{kinds}
Leave the line out when nothing needs to be done."""

NO_SUGGEST = """
If the answer needs a computation that is not done yet, say so and say what would compute it."""


def answer_messages(question, context, stage, flags=None, history=(), note=None):
    kinds = suggest_kinds(stage, flags)
    sug = SUGGEST_HELP.format(kinds="\n".join(f"- {k}: {v}" for k, v in kinds.items())) if kinds else NO_SUGGEST
    st = state_words(flags)
    sys = SYSTEM.format(stage=STAGES.get(stage, stage or "analysis"), state=f" ({st})" if st else "", suggest=sug)
    msgs = [{"role": "system", "content": sys}]
    for h in list(history)[-4:]:
        msgs += [{"role": "user", "content": h["q"]}, {"role": "assistant", "content": h["a"]}]
    user = f"Context:\n{context or '(nothing on this stage yet)'}\n\n"
    if note:
        user += f"Note from the app: {note}\n\n"
    user += f"The scientist: {question.strip()[:3000]}"
    msgs.append({"role": "user", "content": user})
    return msgs


SUGGEST_RE = re.compile(r"^\s*\**\s*SUGGEST\s+([a-z]+)\s*\**\s*:\s*(.+?)\s*$", re.I | re.M)
LABELS = {"labels": "Propose this labels change", "bench": "Suggest the step change", "steer": "Send to the agent",
          "change": "Make this change", "start": "Use as the question"}


def split_suggestion(raw, allowed):
    """(the answer without its SUGGEST line, {kind, text, label} or None). A kind this stage cannot send is dropped
    (and its line removed)."""
    sug = None
    for m in SUGGEST_RE.finditer(raw or ""):
        kind, text = m.group(1).lower(), m.group(2).strip().strip('"“”')
        if kind in allowed and text and sug is None:
            sug = {"kind": kind, "text": text[:600], "label": LABELS.get(kind, "Do this")}
    body = SUGGEST_RE.sub("", raw or "").strip()
    return body, sug


def strip_think(text):
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


# ------------------------------------------------------------------ the core rule: numbers
def _spans(raw):
    """Where citations and code spans are in raw (numbers there are not checked as written numbers)."""
    out = [(m.start(), m.end()) for m in report_mod.CITE_RE.finditer(raw)]
    out += [(m.start(), m.end()) for m in re.finditer(r"`[^`]*`", raw)]
    return out


def check_numbers(raw, store, allowed_text=""):
    """{cited, missing, unsupported: [{text, start, end, context}], matched}: report.check's rule, with positions in
    raw. Allowed without a citation: small counts (0-12), numbers written in allowed_text (the context, the question,
    the conversation) and numbers equal to a stored value (accepted like the report accepts them)."""
    cited = [m.group(1).strip() for m in report_mod.CITE_RE.finditer(raw)]
    missing = sorted({c for c in cited if store.get(c) is None})
    allowed_vals = {report_mod._to_float(m.group(1)) for m in report_mod.NUM_RE.finditer(allowed_text or "")}
    seen = report_mod.numbers_in(allowed_text or "")
    values = [(a.id, a.value, a.unit) for a in store.numbers() if isinstance(a.value, (int, float))
              and a.value is not None and math.isfinite(a.value)]
    spans = _spans(raw)
    unsupported, matched = [], []
    for m in report_mod.NUM_RE.finditer(raw):
        if any(a <= m.start() < b for a, b in spans):
            continue
        v = report_mod._to_float(m.group(1))
        if v is None:
            continue
        if float(v).is_integer() and 0 <= v <= report_mod.SMALL_COUNT and not m.group(2):
            continue
        if v in allowed_vals or report_mod.norm_num(m.group(1)) in seen:
            continue
        hit = report_mod._match(v, m.group(1), values)
        if hit:
            matched.append({"text": m.group(0).strip(), "artifact": hit})
            continue
        unsupported.append({"text": m.group(0).strip(), "start": m.start(), "end": m.end(),
                            "context": raw[max(0, m.start() - 40): m.end() + 20].replace("\n", " ").strip()})
    return {"cited": cited, "missing": missing, "unsupported": unsupported, "matched": matched}


def retry_note(chk):
    parts = []
    if chk["missing"]:
        parts.append("these citations are not stored values: " + ", ".join(f"[[{c}]]" for c in chk["missing"][:8]))
    if chk["unsupported"]:
        parts.append("these numbers are neither a citation nor in the context: "
                     + "; ".join(f"{u['text']} (in \"{u['context']}\")" for u in chk["unsupported"][:8]))
    return ("Your answer was not accepted: " + "; ".join(parts) + ". Write it again: cite stored values as "
            "[[artifact_id]] exactly as listed under Stored values, use only numbers that appear in the context, or "
            "leave the number out and say it is not computed yet.")


def scrub(raw, chk):
    """raw with every unsupported number and every citation of a value that is not stored taken out (UNVERIFIED in
    their place). Returns (text, how many were taken out)."""
    cuts = [(u["start"], u["end"]) for u in chk["unsupported"]]
    bad = set(chk["missing"])
    cuts += [(m.start(), m.end()) for m in report_mod.CITE_RE.finditer(raw) if m.group(1).strip() in bad]
    out, last = [], 0
    for a, b in sorted(cuts):
        if a < last:
            continue
        out.append(raw[last:a])
        out.append(UNVERIFIED)
        last = b
    out.append(raw[last:])
    return "".join(out), len(cuts)


# ------------------------------------------------------------------ errors in plain words
def friendly_error(e):
    """What the scientist reads when the model fails: what happened and what to do, not the exception's name."""
    names = {c.__name__ for c in type(e).__mro__}
    msg = str(e)
    status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
    where = "Settings › Model"
    if names & {"APITimeoutError", "ReadTimeout", "ConnectTimeout", "TimeoutException", "TimeoutError", "Timeout"}:
        return f"The model took too long to answer. Check the VPN and the model connection in {where}, then try again."
    if names & {"APIConnectionError", "ConnectError", "ConnectionError", "ConnectionRefusedError", "NetworkError"} \
            or "connection refused" in msg.lower() or "connection error" in msg.lower():
        return f"The model could not be reached. Check the VPN and the model connection in {where}."
    if "RemoteEndpointRefused" in names:
        return f"{msg[:1].upper()}{msg[1:].rstrip('.')}. Change the model address in {where}."
    if "AuthenticationError" in names or "PermissionDeniedError" in names or status in (401, 403):
        return f"The model server refused the API key. Check the key in {where}."
    if "NotFoundError" in names or status == 404:
        return f"The model server does not serve the model named in {where}. Check the model's name there."
    if "RateLimitError" in names or status == 429:
        return "The model server is busy. Try again in a minute."
    if "BadRequestError" in names and ("context" in msg.lower() or "too long" in msg.lower()):
        return ("The question and what the stage shows are too long for the model. Select one step or one file and "
                "ask again.")
    if status and int(status) >= 500:
        return f"The model server failed (HTTP {status}). Try again in a minute; if it keeps failing, check {where}."
    if "no model is configured" in msg:
        return f"No model is set up. Choose one in {where}."
    return f"The model could not answer. Check the model connection in {where}."
