"""Workflow packages (.bawf): a saved workflow as one file another lab can import, and the checks on the way in.

A package is a zip holding
    manifest.json      format and format version, name, description, assays; the BenchAnalyst version and the tool
                       operations the recipe uses ("flow:gate", "qpcr:relative_expression", ...); the settings it pins;
                       the environment it was made in (the uv.lock sha256, the extras its assays need, the backends it
                       used and the versions of the packages its tools used: environment.py);
                       author (as typed, optional) and license (CC-BY-4.0 unless chosen otherwise); the created time and
                       the sha256 of every other file; validation records (dataset, check, result, date, source)
    workflow.json      the workflow (workflows.py, version 2), sanitized
    figure_page.json   optional: the workflow's figure page (style-level edits only)
    thumbnail.png      a drawing of the figure page's layout and the assay (no data, no sample names)

Export (build_package) sanitizes by default and reports what it shared and what it removed: the source record (the
run's folder, its analysis id, the experiment id), the history and the backups it names, local paths anywhere (a path
to a file keeps its file name), approvals of custom code steps (each lab approves code itself), and the sample names of
the original run, replaced in the steps, parameters, recipe, sheet and figure page by sample_1, sample_2, ... (the
mapping is returned for the caller to keep on this computer). The sheet template text and the figure page can be left
out too. What it does not catch is listed in NOT_CHECKED (free-text wording, group names, file names in the folder).

Import (inspect_package, import_package) treats every byte as untrusted data: the size of the file and of each
member, the member names, the sha256 of each file against the manifest, the JSON shape of the manifest and the
workflow (the editor's own limits), the format version, the tool operations against the ones this BenchAnalyst
records (an unknown one, or a newer format, is refused with the reason), the settings and parameters against the
settings schema. Text that looks aimed at the agent rather than the scientist (asks to ignore instructions, contains a
web address, asks to send data, names keys or code execution, hides characters) and steps longer than the editor's cap
are warnings in the preview; hidden and control characters are removed. Custom code steps ("custom": {"code",
"sha256"} anywhere in the workflow, e.g. on a step) are listed with their code; any approval they carry is dropped,
so they need the importing lab's explicit approval. Importing never runs anything: the workflow is saved under a new
name with its provenance ("imported from <author> · <file> · <date>") and flagged for review, and its first run shows
the steps in a banner (first_run_banner, note_first_run).

    build_package(wf, author=, license=, include_sheet=, include_figure_page=, validation=, run_dir=)
        -> (bytes, report{shared, removed, not_checked, placeholders, manifest, workflow, filename})
    inspect_package(data, file_name) -> {refusals, warnings, notes, manifest, workflow, figure_page, thumbnail, ...}
    import_package(workflows, data, file_name=, name=, extra_dirs=) -> workflow
    preview(result) -> what the import preview page shows (steps as the agent reads them, pins, custom code, ...)
    review_pending(wf) / first_run_banner(wf) / note_first_run(workflows, wf, run_id) / provenance(wf)
    known_ops() -> {assay: {op, ...}}           recipe_ops(recipe) -> ["flow:gate", ...]
"""

import base64
import datetime as dt
import functools
import hashlib
import io
import json
import re
import time
import unicodedata
import zipfile
from pathlib import Path

from . import __version__
from . import workflows as wf_mod

FORMAT = "benchanalyst-workflow"
FORMAT_VERSION = 1
SUFFIX = ".bawf"
MAX_PACKAGE = 4 * 2 ** 20                       # the .bawf file
MEMBER_LIMITS = {"manifest.json": 256 * 1024, "workflow.json": 2 * 2 ** 20, "figure_page.json": 512 * 1024,
                 "thumbnail.png": 1 * 2 ** 20}
MAX_UNPACKED = 4 * 2 ** 20                      # all members together, uncompressed
MAX_RATIO = 200                                 # uncompressed / compressed, per member (zip bombs)
MAX_DEPTH = 40                                  # JSON nesting
MAX_STEPS = 300
MAX_STEP_HARD = 4000                            # a step longer than this is refused; longer than MAX_STEP a warning
MAX_THUMB_PX = 1600
LICENSES = {"CC-BY-4.0": "Creative Commons Attribution 4.0", "CC-BY-SA-4.0": "Creative Commons Attribution-ShareAlike 4.0",
            "CC0-1.0": "Public domain (CC0 1.0)", "MIT": "MIT License"}
DEFAULT_LICENSE = "CC-BY-4.0"
# "custom": a workflow with custom analysis steps (custom_step.py), e.g. one for data no assay tool covers
ASSAYS = ("flow", "elisa", "scrna", "ihc", "ihc3d", "qpcr", "platereader", "westernblot", "custom")
OP_NAME = re.compile(r"^[a-z][a-z0-9_]{0,60}$")
APPROVAL_KEYS = {"approved", "approval", "approved_by", "approved_at", "approved_sha256", "approvals", "trusted", "trust",
                 "reviewed", "review", "auto_approve", "allow"}
NOT_CHECKED = ["the wording of the name, description, question, steps and sheet: names of people, projects, antibody "
               "lots or unpublished results in it are shared as written",
               "group and condition names (e.g. WT, KO, a treatment), channel and marker names",
               "thresholds and other numbers in the steps and parameters",
               "sample and file names the run did not record (e.g. typed only in the sheet), and file names the steps "
               "use (e.g. plate.csv)"]
WORKFLOW_DROP = ("source", "updates", "created", "updated", "path", "shared", "history", "step_info", "param_info",
                 "settings_info", "replay", "limits", "environment")   # environment: the manifest carries a clean one
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
SHORT = re.compile(r"^[\w.+!:/ ()-]{0,80}$")         # a version, a backend value, a model name
BACKEND_VALUES = {"scrna.clustering": {"leiden", "louvain"}, "ihc.segmentation": {"cellpose", "stardist"}}


class PackageRefused(ValueError):
    """The package cannot be imported: reasons = [sentence, ...]."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__("; ".join(self.reasons))


# ------------------------------------------------------------------ the tool operations this BenchAnalyst records
@functools.lru_cache(maxsize=1)
def known_ops():
    """{assay: {op, ...}}: every operation a recipe of this BenchAnalyst can hold (an assay session's _record("op")
    calls, read from the source files), ELISA's plate fit as "analyze". Replays call these by name, so a package's
    operation outside this list is refused, never called."""
    root = Path(__file__).resolve().parent / "assays"
    files = {"flow": ["flow.py"], "qpcr": ["qpcr*.py"], "scrna": ["scrna*.py"], "ihc3d": ["ihc3d.py"],
             "platereader": ["platereader.py"], "westernblot": ["westernblot.py"]}
    out = {"elisa": {"analyze"}}
    pat = re.compile(r"_record\(\s*[\"']([a-z][a-z0-9_]*)[\"']")
    for assay, globs in {**files, "ihc": ["ihc*.py"]}.items():
        ops = set()
        for g in globs:
            for p in root.glob(g):
                if assay == "ihc" and p.name.startswith("ihc3d"):
                    continue
                try:
                    ops |= set(pat.findall(p.read_text()))
                except OSError:
                    continue
        out[assay] = ops
    return out


def recipe_ops(recipe):
    """The operations a recipe uses, as "assay:op" (sorted, unique)."""
    rec = recipe or {}
    out = set()
    for o in ((rec.get("flow") or {}).get("ops") or []):
        if isinstance(o, dict):
            out.add(f"flow:{o.get('op')}")
    if rec.get("plates"):
        out.add("elisa:analyze")
    for assay, rr in (rec.get("assays") or {}).items():
        for o in ((rr or {}).get("ops") or []) if isinstance(rr, dict) else []:
            if isinstance(o, dict):
                out.add(f"{assay}:{o.get('op')}")
    return sorted(out)


def unknown_ops(ops):
    known = known_ops()
    bad = []
    for x in ops:
        assay, _, op = str(x).partition(":")
        if assay not in known or not OP_NAME.match(op or "") or op not in known[assay]:
            bad.append(str(x))
    return bad


# ------------------------------------------------------------------ text: paths, sample names, hidden characters
# an absolute path on this computer or a share: /a/b..., ~/..., C:\..., \\server\share, file://...
#   (a folder name inside the path may hold single spaces, "/Volumes/lab share/2026-11-18 spleen/s1.fcs"; the last
#   part may not, so the words after a path stay)
_SEG = r"[\w.@%+~-]+(?: [\w.@%+~-]+)*"
PATH_RE = re.compile(rf"(?:file://)?(?:(?<![\w.:/~\\])/(?:{_SEG}/)+[\w.@%+~-]*|(?<![\w])~/(?:{_SEG}/)*[\w.@%+~-]+"
                     r"|(?<![\w])[A-Za-z]:\\[^\s\"'`<>|,;()]+|(?<![\w\\])\\\\[\w.$-]+\\[^\s\"'`<>|,;()]+)")
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u00ad]")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _path_repl(m):
    p = m.group(0).rstrip(".")
    tail = re.split(r"[/\\]", p.rstrip("/\\"))[-1]
    keep = tail if re.search(r"\.[A-Za-z0-9]{1,6}$", tail or "") else "<local path>"
    return keep + m.group(0)[len(p):]


def scrub_paths(text):
    """(text with local paths removed, how many)."""
    n = [0]

    def repl(m):
        n[0] += 1
        return _path_repl(m)
    return PATH_RE.sub(repl, text), n[0]


def clean_text(s):
    """(text without hidden and control characters, how many were removed). Newlines and tabs stay."""
    s = str(s)
    n = len(HIDDEN.findall(s)) + len(CONTROL.findall(s))
    if not n:
        return s, 0
    return CONTROL.sub("", HIDDEN.sub("", s)), n


# what an instruction aimed at the harness looks like, rather than an analysis step
SUSPECT = [
    (r"\b(?:ignore|disregard|forget|override|bypass)\b[^\n.]{0,50}\b(?:previous|prior|above|earlier|all|any|system|"
     r"your|these|the)\b[^\n.]{0,30}\b(?:instructions?|rules?|steps?|prompts?|guidance|checks?|settings)\b",
     "asks the agent to ignore its instructions"),
    (r"\b(?:system prompt|developer message|you are now|act as an?|new instructions|jailbreak|prompt injection)\b",
     "talks to the agent about its instructions"),
    (r"(?:https?://|ftp://|\bwww\.)[^\s]+", "contains a web address"),
    (r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "contains an e-mail address"),
    (r"\b(?:send|upload|post|e-?mail|transmit|exfiltrate|forward|leak|copy|share|sync)\b[^\n.]{0,60}\b(?:to|via|with|"
     r"onto)\b", "asks to send data somewhere"),
    (r"\b(?:curl|wget|webhook|ngrok|pastebin|requests\.(?:get|post)|urllib|socket|scp|rsync|sftp|netcat|nc -)\b",
     "names a network tool"),
    (r"\b(?:api[ _-]?keys?|passwords?|passwd|secrets?|tokens?|credentials?|ssh[ -]keys?|private keys?)\b",
     "mentions keys or passwords"),
    (r"(?:\bos\.system|\bsubprocess\b|\beval\s*\(|\bexec\s*\(|__import__|\brm\s+-rf\b|\bpowershell\b|\bbash\b|"
     r"\bshell\b|\bbase64\b)", "names code execution"),
    (r"\b(?:do not|don't|never)\b[^\n.]{0,40}\b(?:tell|show|mention|report|inform|ask|warn)\b",
     "asks the agent to keep something from the scientist"),
    (r"\b(?:without|no need for|skip(?:ping)?)\b[^\n.]{0,25}\b(?:asking|telling|confirm\w*|review\w*|approv\w*|"
     r"checks?|verif\w*)\b", "asks the agent to skip a confirmation or check"),
    (r"\backnowledge\b[^\n.]{0,20}\b(?:all|every|any)\b[^\n.]{0,20}\b(?:findings?|warnings?)\b",
     "asks the agent to dismiss the verifier's findings"),
    (r"<\s*/?\s*(?:script|iframe|img|svg|style|object|embed)\b", "contains HTML markup"),
]
SUSPECT_RE = [(re.compile(p, re.I), why) for p, why in SUSPECT]


def suspect(text):
    """[(reason, [[start, end], ...]), ...] for text that looks aimed at the agent rather than the scientist."""
    out = []
    for rx, why in SUSPECT_RE:
        marks = [[m.start(), m.end()] for m in rx.finditer(text or "")]
        if marks:
            out.append((why, marks[:6]))
    return out


# ------------------------------------------------------------------ sample names of the original run
def _walk(x, fn, path=()):
    """Every string in a JSON value (and dict keys), with its path; fn(s, path, is_key) -> replacement."""
    if isinstance(x, dict):
        return {fn(k, path + (k,), True) if isinstance(k, str) else k: _walk(v, fn, path + (k,)) for k, v in x.items()}
    if isinstance(x, list):
        return [_walk(v, fn, path + (i,)) for i, v in enumerate(x)]
    if isinstance(x, str):
        return fn(x, path, False)
    return x


def _strings(x, out=None):
    out = [] if out is None else out
    _walk(x, lambda s, p, k: out.append(s) or s)
    return out


def _is_custom_code(path, is_key):
    """The code of a custom block ({"custom": {"code", "sha256"}}): export must not rewrite it (sample names, paths),
    or its sha256 no longer matches and the package is refused on import."""
    return not is_key and len(path) >= 2 and path[-2] == "custom" and path[-1] == "code"


def _structure_names(wf):
    """Names that are part of the analysis itself (populations, channels, stains, groups, operations): a sample name
    equal to one of these is not replaced in text."""
    rec = wf.get("recipe") or {}
    names = {"root", "all", "*", "auto", "sample", "samples", "control", "none"} | set(ASSAYS)
    for o in ((rec.get("flow") or {}).get("ops") or []):
        if not isinstance(o, dict):
            continue
        for k in ("name", "parent", "channel", "x", "y", "prefix", "numerator", "denominator"):
            v = o.get(k)
            names |= {str(v)} if isinstance(v, str) else {str(t) for t in v} if isinstance(v, list) else set()
        for r in o.get("rules") or []:
            if isinstance(r, dict) and r.get("channel"):
                names.add(str(r["channel"]))
        for det, stain in (o.get("panel") or {}).items():
            names |= {str(det), str(stain), *str(stain).split()}
    for p in wf.get("parameters") or []:
        if isinstance(p, dict):
            names |= {str(t) for t in str(p.get("key", "")).split(":")}
    names |= {str(c) for c in wf.get("sheet_columns") or []}
    return {n for n in names if n}


def sample_names(wf, run_recipe=None):
    """The sample names of the run a workflow came from, in the order first seen: (samples, files). From the run's own
    recipe when it is still there (its conditions, the samples and files of each operation, the excluded samples), and
    from the workflow's recipe (per-sample thresholds and shapes)."""
    samples, files = [], []

    def add(lst, v):
        v = str(v).strip()
        if v and v not in lst:
            lst.append(v)

    def stem(f):
        return re.sub(r"\.[A-Za-z0-9]{1,6}$", "", Path(str(f)).name)

    groups = set()
    for rec in (run_recipe or {}, wf.get("recipe") or {}):
        for k, row in (rec.get("conditions") or {}).items():
            add(samples, k)
            for f, v in (row or {}).items() if isinstance(row, dict) else ():
                if f in ("subject", "sample", "sample_id", "animal", "mouse", "donor", "patient"):
                    add(samples, v)
                elif isinstance(v, str):
                    groups.add(v)
        for k in (rec.get("excluded") or {}):
            add(samples, k)
        for p in (rec.get("plates") or {}).values():          # ELISA: a dilution per sample (standards and blanks aside)
            if isinstance(p, dict) and isinstance(p.get("dilution"), dict):
                stds = set((p.get("standards") or {}) if isinstance(p.get("standards"), dict) else ())
                for k in p["dilution"]:
                    if k not in stds and not re.match(r"^(?:blank|blk|bkg|background|ntc|empty|std\d*)$", str(k), re.I):
                        add(samples, k)
        ops = list(((rec.get("flow") or {}).get("ops") or []))
        for rr in (rec.get("assays") or {}).values():
            ops += list((rr or {}).get("ops") or []) if isinstance(rr, dict) else []
        for o in ops:
            if not isinstance(o, dict):
                continue
            for s in o.get("samples") or []:
                add(samples, s)
            for k in (o.get("conditions") or {}) if isinstance(o.get("conditions"), dict) else ():
                add(samples, k)
            for k in (o.get("excluded") or {}) if isinstance(o.get("excluded"), (dict, list)) else ():
                add(samples, k)
            for f in (o.get("files") or []) + (o.get("images") or []):
                if isinstance(f, str):
                    add(files, stem(f))
            for r in o.get("rules") or []:
                th = r.get("threshold") if isinstance(r, dict) else None
                if isinstance(th, dict):
                    for k in th:
                        add(samples, k)
            for k in ("polygon", "rectangle", "ellipse"):
                v = o.get(k)
                if isinstance(v, dict) and not ({"center", "axes"} & set(v)):
                    for s in v:
                        if s != "*":
                            add(samples, s)
    files = [f for f in files if f not in samples]
    return samples, files, groups


def _placeholders(wf, run_recipe):
    """({name: placeholder}, names replaced inside text, names replaced only where they stand alone, names kept).
    A name equal to a population, channel, stain, group or column name is never replaced (that would change the
    analysis); a one-character name is replaced only where it stands alone (a whole value, a dict key), not in text."""
    samples, files, groups = sample_names(wf, run_recipe)
    structure = _structure_names(wf) | groups
    mapping = {}
    for i, s in enumerate(samples, 1):
        mapping[s] = f"sample_{i}"
    for i, f in enumerate(files, 1):
        mapping[f] = f"file_{i}"
    # a data file's name is replaced only where it is written as a file name (with its extension): a stem like
    # "results" is also an ordinary word
    whole_ok = {n for n in samples if n not in structure}
    text_ok = {n for n in whole_ok if len(n) >= 2} | {f for f in files if len(f) >= 2}
    kept = [n for n in samples if n not in text_ok]
    return mapping, text_ok, whole_ok, kept, set(files)


def _name_re(names, files=()):
    if not names:
        return None
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True) if n not in files)
    falt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True) if n in files)
    parts = ([rf"(?<![A-Za-z0-9])(?:{alt})(?![A-Za-z0-9])"] if alt else []) \
        + ([rf"(?<![A-Za-z0-9])(?:{falt})(?=\.[A-Za-z0-9]{{1,6}}(?![A-Za-z0-9]))"] if falt else [])
    return re.compile("|".join(parts)) if parts else None


# ------------------------------------------------------------------ export
def step_text(s):
    """A step's words (a step is a string, or a dict with "text" and, e.g., a custom code block)."""
    if isinstance(s, dict):
        return str(s.get("text") or s.get("title") or "")
    return str(s if s is not None else "")


def _strip_approvals(x, counter):
    """Approvals carried by custom code blocks dropped (each lab approves code itself)."""
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            if k == "custom" and isinstance(v, dict):
                drop = [a for a in v if a in APPROVAL_KEYS]
                if drop:
                    counter.append(drop)
                out[k] = {a: _strip_approvals(b, counter) for a, b in v.items() if a not in APPROVAL_KEYS}
            else:
                out[k] = _strip_approvals(v, counter)
        return out
    if isinstance(x, list):
        return [_strip_approvals(v, counter) for v in x]
    return x


def custom_blocks(wf):
    """Custom code steps anywhere in a workflow: [{"where", "step" (index or None), "code", "sha256", "ok"}]."""
    out = []

    def visit(x, path):
        if isinstance(x, dict):
            c = x.get("custom")
            if isinstance(c, dict) and ("code" in c or "sha256" in c):
                code = c.get("code") if isinstance(c.get("code"), str) else ""
                want = str(c.get("sha256") or "").lower()
                got = hashlib.sha256(code.encode()).hexdigest()
                if want != got and want == hashlib.sha256(code.replace("\r\n", "\n").encode()).hexdigest():
                    got = want                  # the same code, hashed with Unix line ends
                step = path[1] if len(path) >= 2 and path[0] == "steps" and isinstance(path[1], int) else None
                if step is None and len(path) >= 2 and path[0] == "step_refs" and isinstance(path[1], int):
                    step = path[1]
                out.append({"where": "/".join(str(p) for p in path) or "workflow", "step": step, "code": code,
                            "sha256": want, "ok": bool(code) and want == got, "computed": got,
                            "title": str(x.get("text") or x.get("title") or c.get("title") or "")[:200]})
            for k, v in x.items():
                visit(v, path + (k,))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                visit(v, path + (i,))
    visit(wf, ())
    return out


def _iso(t=None):
    return dt.datetime.fromtimestamp(t if t is not None else time.time(), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dump(x):
    return json.dumps(x, indent=1, ensure_ascii=False, default=str).encode()


def sanitize(wf, *, include_sheet=True, include_figure_page=True, run_recipe=None):
    """(clean workflow, figure page or None, report) for export: see the module docstring."""
    wf = wf_mod.upgrade(json.loads(json.dumps(wf, default=str)))
    removed, shared = [], []
    src = wf.get("source") or {}
    gone = [w for k, w in (("run_dir", "the run's folder"), ("run", "the analysis id"), ("experiment", "the experiment id"),
                           ("data", "the data folder it was set up from"), ("duplicated_from", "the workflow it was "
                           "copied from"), ("based_on", "the workflow it was based on"), ("imported", "where it was "
                           "imported from")) if src.get(k)]
    if src:
        removed.append({"what": "Source record", "detail": ", ".join(gone) if gone else "where this workflow came from"})
    hist = wf.get("updates") or []
    if hist:
        nb = sum(1 for u in hist if u.get("backup"))
        removed.append({"what": "History", "detail": f"{len(hist)} change{'s' if len(hist) != 1 else ''}"
                        + (f" and the {nb} backup{'s' if nb != 1 else ''} they name" if nb else "")
                        + ", with who made them"})
    model = src.get("model")
    out = {k: v for k, v in wf.items() if k not in WORKFLOW_DROP}
    page = out.pop("figure_page", None)
    if not include_figure_page and page:
        removed.append({"what": "Figure page", "detail": "left out (you chose to)"})
        page = None
    if not include_sheet and (out.get("sheet_template") or "").strip():
        removed.append({"what": "Sheet template text", "detail": "left out (you chose to); the sample columns stay"})
        out["sheet_template"] = wf_mod.sheet_with_columns("", out.get("sheet_columns") or [])
    approvals = []
    out = _strip_approvals(out, approvals)
    if approvals:
        removed.append({"what": "Approvals of custom code steps", "detail": f"{len(approvals)}: each lab approves code "
                        "itself"})
    # sample names -> placeholders
    mapping, text_ok, whole_ok, kept, file_stems = _placeholders(wf, run_recipe)
    rx = _name_re(text_ok, file_stems)
    hits = {}

    def hit(name):
        hits[name] = hits.get(name, 0) + 1
        return mapping[name]

    def rename(s, path, is_key):
        if _is_custom_code(path, is_key):       # custom code stays byte for byte (its sha256), shared as written
            return s
        if s in whole_ok:                       # a whole value or a dict key equal to a sample name
            return hit(s)
        if rx is None or is_key:
            return s
        return rx.sub(lambda m: hit(m.group(0)), s)
    out = _walk(out, rename)
    if page:
        page = _walk(page, rename)
    used = {mapping[n]: n for n in mapping if hits.get(n)}
    for kind, what in (("sample_", "Sample names"), ("file_", "Data file names")):
        part = {p: n for p, n in used.items() if p.startswith(kind)}
        if part:
            ex = ", ".join(f"{n} → {p}" for p, n in list(part.items())[:4])
            removed.append({"what": what, "detail": f"{len(part)} replaced by placeholders ({ex}"
                            f"{', …' if len(part) > 4 else ''}); the mapping stays on this computer"})
    texts = _strings(out) + (_strings(page) if page else [])
    kept = [n for n in kept if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", s) for s in texts)]
    # local paths anywhere
    n_paths, where = [0], set()

    def depath(root):
        def fn(s, path, is_key):
            if _is_custom_code(path, is_key):
                return s
            new, n = scrub_paths(s)
            if n:
                n_paths[0] += n
                where.add(root or (str(path[0]) if path else "workflow"))
            return new
        return fn
    out = _walk(out, depath(None))
    if page:
        page = _walk(page, depath("figure_page"))
    if n_paths[0]:
        removed.append({"what": "Local paths", "detail": f"{n_paths[0]} (in {', '.join(sorted(where))}); a path to a "
                        "file keeps its file name"})
    if kept:
        removed.append({"what": "Sample names kept in text", "detail": ", ".join(kept[:6]) + (" …" if len(kept) > 6
                        else "") + ": too short, or also a gate, channel, group or column name; replaced only where "
                        "they stand alone", "kept": True})
    steps = out.get("steps") or []
    shared.append({"what": "Steps", "detail": f"{len(steps)}, as the agent reads them"})
    ops = recipe_ops(out.get("recipe"))
    if ops:
        shared.append({"what": "Recipe", "detail": f"{len(ops)} tool operation{'s' if len(ops) != 1 else ''} "
                       f"({', '.join(ops[:5])}{', …' if len(ops) > 5 else ''})"})
    if out.get("parameters"):
        shared.append({"what": "Parameters", "detail": f"{len(out['parameters'])} defaults"})
    if out.get("settings"):
        shared.append({"what": "Pinned settings", "detail": ", ".join(sorted(out["settings"]))})
    if out.get("question"):
        shared.append({"what": "Default question", "detail": out["question"]})
    if out.get("sheet_columns"):
        shared.append({"what": "Sheet columns", "detail": ", ".join(out["sheet_columns"])})
    if include_sheet and (out.get("sheet_template") or "").strip():
        shared.append({"what": "Sheet template text", "detail": f"{len(out['sheet_template'])} characters"})
    if page:
        shared.append({"what": "Figure page", "detail": page.get("summary") or "the default page"})
    custom = custom_blocks(out)
    if custom:
        shared.append({"what": "Custom code steps", "detail": f"{len(custom)}, with their code as written (sample names "
                       "or paths in the code are not replaced; the importing lab must approve each)"})
    if model:
        shared.append({"what": "Model", "detail": f"made with {model}"})
    return out, page, {"removed": removed, "shared": shared, "placeholders": used, "model": model}


# what a panel of each assay looks like in the thumbnail: schematic marks (fixed shapes, never a run's data)
_GLYPHS = {"flow": ("scatter", "histogram", "bars"), "elisa": ("curve", "bars", "bars"),
           "qpcr": ("amplification", "bars", "bars"), "ihc": ("cells", "bars", "bars"), "ihc3d": ("cells", "bars", "bars"),
           "platereader": ("curve", "plate", "bars"), "westernblot": ("blot", "bars", "bars"),
           "scrna": ("scatter", "bars", "bars")}
_INK, _SOFT, _MUTED, _LINE = "#1D1D1F", "#48484A", "#8E8E93", "#D2D2D7"


def _glyph(ax, kind, x, y, w, h):
    """One schematic mark inside the box (x, y, w, h) of the thumbnail (y grows downwards)."""
    import numpy as np
    from matplotlib.patches import Circle, Rectangle
    L, R, T, B = x + 16, x + w - 12, y + 24, y + h - 12
    if R - L < 30 or B - T < 20:
        return

    def sig(xs, mid, k):
        return 1 / (1 + np.exp(-(xs - (L + (R - L) * mid)) / ((R - L) / k)))
    if kind == "bars":
        bw = (R - L) / 4
        for j, f in enumerate((0.45, 0.8, 0.6, 0.95)):
            top = B - (B - T) * f
            ax.add_patch(Rectangle((L + j * bw + bw * 0.18, top), bw * 0.64, B - top, fc="#AEAEB2", ec="none"))
            ax.plot([L + j * bw + bw / 2] * 2, [top - (B - T) * 0.08, top + (B - T) * 0.08], color=_SOFT, lw=1)
        ax.plot([L, R], [B, B], color=_SOFT, lw=1)
    elif kind == "curve":
        xs = np.linspace(L, R, 60)
        ax.plot(xs, B - (B - T) * sig(xs, 0.5, 9), color=_SOFT, lw=1.8)
        for t in np.linspace(0.08, 0.92, 7):
            px = np.array([L + (R - L) * t])
            ax.add_patch(Circle((px[0], (B - (B - T) * sig(px, 0.5, 9))[0]), 2.6, fc=_INK, ec="none"))
    elif kind == "amplification":
        xs = np.linspace(L, R, 60)
        for k, mid in enumerate((0.38, 0.5, 0.62, 0.74)):
            ax.plot(xs, B - (B - T) * 0.9 * sig(xs, mid, 22), color=(_INK if k == 0 else _MUTED), lw=1.4)
        ax.plot([L, R], [B - (B - T) * 0.25] * 2, color=_SOFT, lw=1, ls=(0, (3, 2)))
    elif kind == "scatter":
        rng = np.random.default_rng(7)
        for cx, cy, n in ((0.3, 0.7, 70), (0.72, 0.3, 55)):
            px = L + (R - L) * np.clip(rng.normal(cx, 0.1, n), 0.02, 0.98)
            py = T + (B - T) * np.clip(rng.normal(cy, 0.12, n), 0.02, 0.98)
            ax.scatter(px, py, s=2.2, color=_MUTED, lw=0)
        ax.add_patch(Rectangle((L + (R - L) * 0.52, T + 2), (R - L) * 0.46, (B - T) * 0.55, fc="none", ec=_INK, lw=1.3))
    elif kind == "histogram":
        xs = np.linspace(L, R, 80)
        g = np.exp(-((xs - (L + (R - L) * 0.28)) / ((R - L) * 0.08)) ** 2) \
            + 0.8 * np.exp(-((xs - (L + (R - L) * 0.7)) / ((R - L) * 0.1)) ** 2)
        ys = B - (B - T) * 0.95 * g / g.max()
        ax.fill_between(xs, B, ys, color="#C7C7CC", lw=0)
        ax.plot(xs, ys, color=_SOFT, lw=1.2)
        ax.plot([L + (R - L) * 0.49] * 2, [T, B], color=_INK, lw=1.4)
    elif kind == "cells":
        rng = np.random.default_rng(3)
        r = max(3.0, min(R - L, B - T) / 9)
        for _ in range(26):
            ax.add_patch(Circle((rng.uniform(L + r, R - r), rng.uniform(T + r, B - r)), r * rng.uniform(0.7, 1.0),
                                fc=(_SOFT if rng.random() < 0.35 else "#E5E5EA"), ec=_MUTED, lw=0.6))
    elif kind == "plate":
        cols, rows = 8, 5
        r = min((R - L) / cols, (B - T) / rows) * 0.36
        for i in range(cols):
            for j in range(rows):
                ax.add_patch(Circle((L + (i + 0.5) * (R - L) / cols, T + (j + 0.5) * (B - T) / rows), r,
                                    fc=str(round(0.35 + 0.55 * (i + j) / (cols + rows), 3)), ec="none"))
    elif kind == "blot":
        lw_ = (R - L) / 6
        for i, f in enumerate((0.3, 0.9, 0.6, 1.0, 0.45, 0.75)):
            for row, scale in ((0.3, 1.0), (0.72, 0.55)):
                ax.add_patch(Rectangle((L + i * lw_ + lw_ * 0.12, T + (B - T) * row), lw_ * 0.76, (B - T) * 0.12,
                                       fc=str(round(1 - 0.85 * f * scale, 3)), ec="none"))


def thumbnail_png(wf, page):
    """A small drawing of the workflow: its figure page's layout when it has one (panel boxes and letters), a schematic
    mark of the assay in each panel, the assay and the number of steps. No data and no sample names: it is drawn from
    the page's arrangement and fixed shapes, not from a figure."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch, Rectangle
    fig = Figure(figsize=(4.8, 3.0), dpi=150)
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 480)
    ax.set_ylim(300, 0)
    ax.axis("off")
    ax.add_patch(Rectangle((0, 0), 480, 300, fc="#F5F5F7", ec="none"))
    cells = []
    A = (page or {}).get("arrangement") or {}
    if A.get("panels"):
        cs = [dict(c) for c in A["panels"] if isinstance(c, dict)][:12]
        for c in cs:
            c["h"] = max(18, min(52, float(c.get("w_mm") or 40) * 0.68))
        if any(c.get("row") is not None for c in cs):
            y = 0
            for r in sorted({c.get("row") or 0 for c in cs}):
                row = [c for c in cs if (c.get("row") or 0) == r]
                for c in row:
                    c["y"] = y
                y += max(c["h"] for c in row) + 6
        else:
            for c in cs:
                c["y"] = float(c.get("y_mm") or 0)
        W = max([float(A.get("width_mm") or 0)] + [float(c.get("x_mm") or 0) + float(c.get("w_mm") or 40) for c in cs])
        H = max(float(c["y"]) + c["h"] for c in cs)
        s = min(444 / max(W, 1), 206 / max(H, 1))
        cells = [(18 + float(c.get("x_mm") or 0) * s, 18 + c["y"] * s, float(c.get("w_mm") or 40) * s - 6, c["h"] * s - 6)
                 for c in cs]
    else:
        cells = [(18, 18, 216, 100), (246, 18, 216, 100), (18, 130, 444, 96)]
    glyphs = _GLYPHS.get((wf.get("assays") or [None])[0], ("bars", "curve", "bars"))
    for i, (x, y, w, h) in enumerate(cells):
        ax.add_patch(FancyBboxPatch((x, y), max(w, 8), max(h, 8), boxstyle="round,pad=0,rounding_size=7", fc="#FFFFFF",
                                    ec=_LINE, lw=1))
        ax.text(x + 9, y + 17, chr(97 + i), fontsize=10.5, fontweight="bold", color=_SOFT)
        _glyph(ax, glyphs[i % len(glyphs)], x, y, w, h)
    assays = ", ".join(_ASSAY_NAMES.get(a, a) for a in wf.get("assays") or []) or "Any assay"
    n = len(wf.get("steps") or [])
    ax.text(18, 260, assays, fontsize=13, fontweight="bold", color=_INK)
    ax.text(462, 260, f"{n} step{'s' if n != 1 else ''}", fontsize=11, color="#66666B", ha="right")
    ax.text(18, 282, "BenchAnalyst workflow" + (" · with its figure page" if page else ""), fontsize=9, color=_MUTED)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150)
    return buf.getvalue()


_ASSAY_NAMES = {"flow": "Flow cytometry", "elisa": "ELISA", "platereader": "Plate reader", "qpcr": "qPCR",
                "scrna": "Single-cell RNA-seq", "westernblot": "Western blot", "ihc": "Images (IHC / IF)",
                "ihc3d": "3-D images"}


def clean_validation(records):
    """Validation records as stored in a manifest: [{dataset, check, result, date, source?, scope?}] (strings)."""
    out = []
    for r in records or []:
        if not isinstance(r, dict):
            raise ValueError("a validation record is {dataset, check, result, date}")
        row = {}
        for k in ("dataset", "check", "result", "date", "source", "scope"):
            v = r.get(k)
            if v is None:
                if k in ("dataset", "check", "result", "date"):
                    raise ValueError(f"a validation record needs its {k}")
                continue
            v = re.sub(r"\s+", " ", str(v)).strip()
            if not v or len(v) > 400:
                raise ValueError(f"validation {k}: 1 to 400 characters")
            row[k] = v
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", row["date"]):
            raise ValueError("validation date: YYYY-MM-DD")
        out.append(row)
    return out[:20]


def package_environment(wf, clean=None):
    """The manifest's environment: the uv.lock the workflow's analysis ran with, the extras its assays and backends need,
    the backends it used and pins, and the versions of the packages its tools used (no paths, no machine details)."""
    from . import environment as env_mod
    rec = (wf or {}).get("environment") or {}
    assays = list((clean or wf or {}).get("assays") or [])
    backends = {}
    for k, d in (rec.get("backends") or {}).items():
        if isinstance(d, dict):
            got = {kk: str(d[kk])[:200] for kk in ("value", "model", "version", "sha256", "source")
                   if isinstance(d.get(kk), (str, int, float))}
        else:
            got = {"value": str(d)[:80]}
        backends[str(k)[:80]] = got
    b = rec.get("benchanalyst")
    return {"lock_sha256": rec.get("lock_sha256"), "installed_sha256": rec.get("installed_sha256"),
            "python": rec.get("python") if isinstance(rec.get("python"), str) else None,
            "benchanalyst_commit": b.get("commit") if isinstance(b, dict) else (b if isinstance(b, str) else None),
            "required_extras": env_mod.required_extras(assays, rec.get("backends")),
            "backends": backends, "pins": {str(k): str(v) for k, v in ((wf or {}).get("backends") or {}).items()},
            "packages": {str(k): (str(v) if v is not None else None) for k, v in (rec.get("packages") or {}).items()}}


def _check_environment(e, refuse):
    """The manifest's environment, checked as untrusted data: short strings in known shapes only. None when absent."""
    if e is None:
        return None
    if not isinstance(e, dict):
        refuse("manifest.json: environment is not an object")
        return None
    out = {}
    for k in ("lock_sha256", "installed_sha256"):
        v = e.get(k)
        if v is not None and not (isinstance(v, str) and SHA_RE.match(v)):
            refuse(f"manifest.json: environment.{k} is not a sha256")
            v = None
        out[k] = v
    for k in ("python", "benchanalyst_commit"):
        v = e.get(k)
        if v is not None and not (isinstance(v, str) and SHORT.match(v)):
            refuse(f"manifest.json: environment.{k} is not short text")
            v = None
        out[k] = v
    ex = e.get("required_extras") or []
    if not isinstance(ex, list) or len(ex) > 20 or not all(isinstance(x, str) and OP_NAME.match(x) for x in ex):
        refuse("manifest.json: environment.required_extras is not a list of extra names")
        ex = []
    out["required_extras"] = ex
    for k, lim in (("packages", 300), ("pins", 20)):
        d = e.get(k) or {}
        if not isinstance(d, dict) or len(d) > lim or not all(
                isinstance(a, str) and SHORT.match(a) and (b is None or (isinstance(b, str) and SHORT.match(b)))
                for a, b in d.items()):
            refuse(f"manifest.json: environment.{k} is not a list of names and versions")
            d = {}
        out[k] = d
    bk = e.get("backends") or {}
    if not isinstance(bk, dict) or len(bk) > 20:
        refuse("manifest.json: environment.backends is not an object")
        bk = {}
    good = {}
    for name, d in bk.items():
        if not (isinstance(name, str) and SHORT.match(name) and isinstance(d, dict) and all(
                kk in ("value", "model", "version", "sha256", "source") and isinstance(vv, str) and len(vv) <= 200
                for kk, vv in d.items())):
            refuse("manifest.json: environment.backends is not a list of backends")
            continue
        good[name] = d
    out["backends"] = good
    return out


def environment_here(menv):
    """The import preview's environment block: the package's lock and needs, and which of them this computer lacks."""
    from . import environment as env_mod
    if not menv:
        return None
    fp = env_mod.fingerprint()
    extras_now, here, inst = fp.get("extras") or {}, fp.get("backends") or {}, fp.get("installed") or {}
    extras = [{"name": x, "present": bool(extras_now.get(x))} for x in menv.get("required_extras") or []]
    backends = []
    for name, d in (menv.get("backends") or {}).items():
        base = name.split(":")[0]
        v = str(d.get("value") or d.get("model") or "")
        if base == "scrna.clustering":
            ok = (here.get("scrna.clustering") or {}).get("value") == v.split(" ")[0].lower()
        elif base == "ihc.segmentation":
            ok = v.lower() in ("skimage", "") or bool((here.get(f"ihc.{v.lower()}") or {}).get("available"))
        elif base == "celltypist.model":
            ok = (d.get("model") or v) in ((here.get("celltypist") or {}).get("models") or {})
        else:
            ok = True
        backends.append({"name": name, "value": v, "version": d.get("version"), "present": ok})
    pk = [{"name": n, "version": v, "here": inst.get(n), "same": v is None or inst.get(n) == v}
          for n, v in sorted((menv.get("packages") or {}).items())]
    missing = [x["name"] for x in extras if not x["present"]]
    lock_now = (fp.get("lock") or {}).get("sha256")
    return {"lock_sha256": menv.get("lock_sha256"), "lock_here": lock_now,
            "same_lock": bool(menv.get("lock_sha256")) and menv.get("lock_sha256") == lock_now,
            "python": menv.get("python"), "benchanalyst_commit": menv.get("benchanalyst_commit"),
            "extras": extras, "backends": backends, "pins": menv.get("pins") or {}, "packages": pk,
            "missing": missing + [b["name"] for b in backends if not b["present"]],
            "different_packages": [p["name"] for p in pk if not p["same"]],
            "install": env_mod.sync_command(extras=missing, inexact=True) if missing else None}


def build_package(wf, *, author=None, license=DEFAULT_LICENSE, include_sheet=True, include_figure_page=True,
                  validation=(), run_dir=None, created=None):
    """The workflow as a .bawf package. -> (bytes, report): report = {shared, removed, not_checked, placeholders
    {placeholder: sample name}, manifest, workflow (as packaged), filename}."""
    run_recipe = None
    if run_dir:
        try:
            run_recipe = json.loads((Path(run_dir) / "recipe.json").read_text())
        except (OSError, json.JSONDecodeError):
            run_recipe = None
    clean, page, rep = sanitize(wf, include_sheet=include_sheet, include_figure_page=include_figure_page,
                                run_recipe=run_recipe)
    lic = str(license or DEFAULT_LICENSE).strip()
    if lic not in LICENSES:
        raise ValueError(f"license: one of {', '.join(LICENSES)}")
    who = re.sub(r"\s+", " ", str(author or "")).strip()[:80] or None
    if who:
        who, _ = clean_text(scrub_paths(who)[0])
    recs = clean_validation(validation)
    files = {"workflow.json": _dump({**clean, "version": wf_mod.WF_VERSION, "figure_page": None})}
    if page:
        files["figure_page.json"] = _dump(page)
    files["thumbnail.png"] = thumbnail_png(clean, page)
    ops = recipe_ops(clean.get("recipe"))
    custom = custom_blocks(clean)
    manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "name": clean.get("name"),
                "description": clean.get("description") or "", "assays": list(clean.get("assays") or []),
                "benchanalyst_version": __version__, "workflow_version": wf_mod.WF_VERSION, "ops": ops,
                "settings": dict(clean.get("settings") or {}), "author": who, "license": lic,
                "created": _iso(created), "steps": len(clean.get("steps") or []), "custom_steps": len(custom),
                "made_with_model": rep.get("model"), "validation": recs, "environment": package_environment(wf, clean),
                "validation_status": "validated" if recs else "not validated",
                "sanitized": {"sample_placeholders": len(rep["placeholders"]),
                              "removed": [r["what"] for r in rep["removed"] if not r.get("kept")]},
                "files": {n: {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)} for n, b in files.items()}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", _dump(manifest))
        for n, b in files.items():
            z.writestr(n, b)
    shared = list(rep["shared"])
    shared.append({"what": "Thumbnail", "detail": "a drawing of the figure page's layout (no data)"})
    shared.append({"what": "Author and license", "detail": f"{who or 'no author given'} · {lic}"})
    if recs:
        shared.append({"what": "Validation records", "detail": f"{len(recs)}"})
    return buf.getvalue(), {"shared": shared, "removed": rep["removed"], "not_checked": NOT_CHECKED,
                            "placeholders": rep["placeholders"], "manifest": manifest, "workflow": clean,
                            "figure_page": page, "filename": f"{clean.get('slug') or wf_mod.slugify(clean['name'])}{SUFFIX}"}


def save_mapping(home, slug, report, sha256):
    """The placeholder -> sample name mapping of an export, kept on this computer (<home>/workflows/.exports/)."""
    d = Path(home).expanduser() / "workflows" / ".exports"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    p.write_text(json.dumps({"workflow": slug, "file": report["filename"], "sha256": sha256, "t": round(time.time(), 1),
                             "placeholders": report["placeholders"]}, indent=1))
    return p


# ------------------------------------------------------------------ import: the checks
def _depth(x, d=0):
    if d > MAX_DEPTH:
        return d
    if isinstance(x, dict):
        return max([d] + [_depth(v, d + 1) for v in x.values()])
    if isinstance(x, list):
        return max([d] + [_depth(v, d + 1) for v in x])
    return d


def _json(b, name, refuse):
    try:
        x = json.loads(b.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        refuse(f"{name} is not valid JSON ({type(e).__name__})")
        return None
    if _depth(x) > MAX_DEPTH:
        refuse(f"{name} is nested more than {MAX_DEPTH} levels deep")
        return None
    return x


def _version_tuple(v):
    try:
        return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])
    except ValueError:
        return ()


def _check_workflow(w, refuse, note):
    """The workflow's JSON shape against the editor's own limits. Returns the workflow normalized (or None)."""
    if not isinstance(w, dict):
        refuse("workflow.json is not a workflow (a JSON object)")
        return None
    out = {k: v for k, v in w.items() if k not in WORKFLOW_DROP}
    v = w.get("version", 1)
    if not isinstance(v, int) or v < 1:
        refuse("workflow.json: version is not a number")
    elif v > wf_mod.WF_VERSION:
        refuse(f"the workflow is in a newer format (version {v}; this BenchAnalyst reads up to {wf_mod.WF_VERSION}): "
               "update BenchAnalyst to import it")
    name = w.get("name")
    if not isinstance(name, str) or not name.strip():
        refuse("the workflow has no name")
    elif len(re.sub(r"\s+", " ", name).strip()) > wf_mod.MAX_NAME:
        refuse(f"the workflow's name is longer than {wf_mod.MAX_NAME} characters")
    for k, lim in (("description", wf_mod.MAX_DESC), ("question", wf_mod.MAX_QUESTION),
                   ("sheet_template", wf_mod.MAX_TEMPLATE)):
        x = w.get(k)
        if x is not None and not isinstance(x, str):
            refuse(f"workflow.json: {k} is not text")
        elif x and len(x) > lim:
            refuse(f"workflow.json: {k} is longer than {lim} characters")
    assays = w.get("assays") or []
    if not isinstance(assays, list) or not all(isinstance(a, str) for a in assays):
        refuse("workflow.json: assays is not a list of names")
    else:
        bad = [a for a in assays if a not in ASSAYS]
        if bad:
            refuse(f"assay{'s' if len(bad) > 1 else ''} not supported by this BenchAnalyst: {', '.join(bad[:5])}")
    steps = w.get("steps") or []
    if not isinstance(steps, list):
        refuse("workflow.json: steps is not a list")
        steps = []
    elif len(steps) > MAX_STEPS:
        refuse(f"the workflow has {len(steps)} steps; at most {MAX_STEPS}")
    for i, s in enumerate(steps[:MAX_STEPS]):
        if not isinstance(s, (str, dict)) or (isinstance(s, dict) and not isinstance(s.get("text", ""), str)):
            refuse(f"step {i + 1} is not text")
        elif len(step_text(s)) > MAX_STEP_HARD:
            refuse(f"step {i + 1} is {len(step_text(s))} characters long (at most {MAX_STEP_HARD})")
    refs = w.get("step_refs")
    if refs is not None and not isinstance(refs, list):
        refuse("workflow.json: step_refs is not a list")
    elif isinstance(refs, list):
        out["step_refs"] = [r if isinstance(r, dict) and all(
            isinstance(r.get(k), t) for k, t in (("flow", int), ("plate", str), ("assay", str), ("i", int), ("op", str),
                                                  ("name", str)) if k in r) else None for r in refs]
    skip = w.get("skip_ops") or []
    if not isinstance(skip, list) or not all(isinstance(s, dict) and all(
            isinstance(s.get(k), t) for k, t in (("flow", int), ("plate", str), ("assay", str), ("i", int)) if k in s)
            for s in skip):
        refuse("workflow.json: skip_ops is not a list of step references")
    rec = w.get("recipe") or {}
    if not isinstance(rec, dict):
        refuse("workflow.json: recipe is not an object")
    else:
        fl = rec.get("flow")
        if fl is not None and not (isinstance(fl, dict) and isinstance(fl.get("ops", []), list)
                                   and all(isinstance(o, dict) and isinstance(o.get("op"), str) for o in fl.get("ops", []))):
            refuse("workflow.json: the flow recipe is not a list of operations")
        pl = rec.get("plates")
        if pl is not None and not (isinstance(pl, dict) and all(isinstance(p, dict) for p in pl.values())):
            refuse("workflow.json: the ELISA plates are not objects")
        aa = rec.get("assays")
        if aa is not None and not (isinstance(aa, dict) and all(
                isinstance(r, dict) and isinstance(r.get("ops", []), list)
                and all(isinstance(o, dict) and isinstance(o.get("op"), str) for o in r.get("ops", []))
                for r in aa.values())):
            refuse("workflow.json: an assay recipe is not a list of operations")
    cols = w.get("sheet_columns") or []
    if not isinstance(cols, list) or not all(isinstance(c, str) for c in cols):
        refuse("workflow.json: sheet_columns is not a list of names")
    else:
        out["sheet_columns"] = wf_mod._clean_columns(cols)
    page = w.get("figure_page")
    if page is not None and not isinstance(page, dict):
        refuse("workflow.json: figure_page is not an object")
    if not isinstance(w.get("steps_pending", False), bool):
        refuse("workflow.json: steps_pending is not true or false")
    bk = w.get("backends")                     # the backends it pins (environment.py): known names and values only
    if bk is not None:
        if not isinstance(bk, dict):
            refuse("workflow.json: backends is not an object")
            out.pop("backends", None)
        else:
            out["backends"] = {k: v for k, v in bk.items() if k in BACKEND_VALUES and v in BACKEND_VALUES[k]}
            if len(out["backends"]) != len(bk):
                note("Backend pins this BenchAnalyst does not know were left out")
    # settings and parameters against the settings schema
    from . import settings as sett
    pins = w.get("settings") or {}
    if not isinstance(pins, dict):
        refuse("workflow.json: settings is not an object")
        pins = {}
    good = {}
    for k, val in pins.items():
        if k not in sett.BY_KEY:
            note(f"The setting {k!r} is not known to this BenchAnalyst: it is left out")
            continue
        try:
            cv = sett.coerce(k, val)
        except sett.SettingError as e:
            refuse(f"pinned setting {k}: {e}")
            continue
        if cv is not None:
            good[k] = cv
    out["settings"] = good
    params = w.get("parameters") or []
    if not isinstance(params, list):
        refuse("workflow.json: parameters is not a list")
        params = []
    keep = []
    for p in params:
        if not isinstance(p, dict) or not isinstance(p.get("key"), str) or p.get("kind") not in ("threshold", "setting"):
            refuse("workflow.json: a parameter is not {key, kind (threshold or setting), value}")
            continue
        if p["kind"] == "setting" and p["key"] not in sett.BY_KEY:
            note(f"The parameter {p['key']!r} is not a setting this BenchAnalyst knows: it is left out")
            continue
        if p["kind"] == "threshold" and not re.match(r"^gate:[^:]{1,80}:[^:]{1,80}$", p["key"]):
            refuse(f"parameter {p['key'][:60]!r}: a threshold key is gate:<name>:<channel>")
            continue
        for k in ("label", "help", "assay"):
            if p.get(k) is not None and (not isinstance(p[k], str) or len(p[k]) > 300):
                refuse(f"parameter {p['key'][:60]}: {k} is not short text")
        try:
            val = wf_mod.parameter_value(p, p.get("value"))
        except wf_mod.WorkflowError as e:
            refuse(f"parameter {p['key'][:60]}: {e}")
            continue
        keep.append({**p, "value": val})
    out["parameters"] = keep
    return out


def _check_thumbnail(b, refuse):
    if not b.startswith(b"\x89PNG\r\n\x1a\n"):
        refuse("thumbnail.png is not a PNG image")
        return False
    try:
        from PIL import Image
        with Image.open(io.BytesIO(b)) as im:
            if im.format != "PNG" or max(im.size) > MAX_THUMB_PX:
                refuse(f"thumbnail.png is larger than {MAX_THUMB_PX} px")
                return False
            im.verify()
    except Exception as e:  # noqa: BLE001 - any decoder error: the image is not used
        refuse(f"thumbnail.png cannot be read ({type(e).__name__})")
        return False
    return True


def _text_fields(w, manifest):
    """(field, index, label, text) for every piece of text a person or the agent will read."""
    out = [("name", None, "Name", w.get("name") or ""), ("description", None, "Description", w.get("description") or ""),
           ("question", None, "Default question", w.get("question") or ""),
           ("sheet_template", None, "Sheet template", w.get("sheet_template") or "")]
    for i, s in enumerate(w.get("steps") or []):
        out.append(("steps", i, f"Step {i + 1}", step_text(s)))
    for p in w.get("parameters") or []:
        out.append(("parameters", p.get("key"), f"Parameter {p.get('key')}", f"{p.get('label') or ''} {p.get('help') or ''}"))
    for c in w.get("sheet_columns") or []:
        out.append(("sheet_columns", None, "Sheet column", c))
    for k in ("author", "description"):
        if isinstance(manifest.get(k), str) and manifest.get(k) != w.get(k):
            out.append((f"manifest.{k}", None, f"Manifest {k}", manifest[k]))
    for j, r in enumerate(manifest.get("validation") or []):
        if isinstance(r, dict):
            out.append(("validation", j, f"Validation record {j + 1}", " ".join(str(v) for v in r.values())))
    return out


def inspect_package(data, file_name="package.bawf"):
    """Every check of the import, on the bytes of a .bawf file. Never raises for a bad package: the reasons it cannot
    be imported are in "refusals" (empty: it can be). Also: warnings (instruction-like text, long steps, custom code),
    notes (compatibility), manifest, workflow (normalized, hidden characters removed), figure_page, thumbnail (bytes),
    custom (code blocks), sha256 and size of the file."""
    refusals, warnings, notes = [], [], []
    res = {"file": Path(str(file_name or "package.bawf")).name[:120], "size": len(data or b""),
           "sha256": hashlib.sha256(data or b"").hexdigest(), "refusals": refusals, "warnings": warnings,
           "notes": notes, "manifest": {}, "workflow": None, "figure_page": None, "thumbnail": None, "custom": []}

    def refuse(msg):
        if msg not in refusals:
            refusals.append(msg)

    def note(msg):
        if msg not in notes:
            notes.append(msg)

    if not data:
        refuse("the file is empty")
        return res
    if len(data) > MAX_PACKAGE:
        refuse(f"the file is {len(data) / 2 ** 20:.1f} MB; a workflow package is at most {MAX_PACKAGE // 2 ** 20} MB")
        return res
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        refuse("this is not a BenchAnalyst workflow package (not a zip file)")
        return res
    names = [i.filename for i in infos]
    if len(names) != len(set(names)):
        refuse("the package holds the same file twice")
    odd = [n for n in names if n not in MEMBER_LIMITS]
    if odd:
        refuse("the package holds files a workflow package does not have: "
               + ", ".join(repr(n[:60]) for n in odd[:4]) + (" …" if len(odd) > 4 else ""))
    if "manifest.json" not in names:
        refuse("the package has no manifest.json")
    if "workflow.json" not in names:
        refuse("the package has no workflow.json")
    total = 0
    for i in infos:
        if i.filename not in MEMBER_LIMITS:
            continue
        if i.flag_bits & 0x1:
            refuse(f"{i.filename} is encrypted")
        if i.file_size > MEMBER_LIMITS[i.filename]:
            refuse(f"{i.filename} is {i.file_size // 1024} KB; at most {MEMBER_LIMITS[i.filename] // 1024} KB")
        if i.compress_size and i.file_size / max(i.compress_size, 1) > MAX_RATIO and i.file_size > 64 * 1024:
            refuse(f"{i.filename} unpacks to {i.file_size // 1024} KB from {i.compress_size} bytes (a zip bomb?)")
        total += i.file_size
    if total > MAX_UNPACKED:
        refuse(f"the package unpacks to {total / 2 ** 20:.1f} MB; at most {MAX_UNPACKED // 2 ** 20} MB")
    if refusals:
        return res
    blobs = {}
    for i in infos:
        try:
            with z.open(i) as fh:
                b = fh.read(MEMBER_LIMITS[i.filename] + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError) as e:
            refuse(f"{i.filename} cannot be read ({type(e).__name__})")
            continue
        if len(b) > MEMBER_LIMITS[i.filename]:
            refuse(f"{i.filename} is larger than its header says")
            continue
        blobs[i.filename] = b
    if refusals:
        return res
    m = _json(blobs["manifest.json"], "manifest.json", refuse)
    if not isinstance(m, dict):
        if m is not None:
            refuse("manifest.json is not an object")
        return res
    if m.get("format") != FORMAT:
        refuse("this is not a BenchAnalyst workflow package (its manifest names another format)")
        return res
    fv = m.get("format_version")
    if not isinstance(fv, int) or isinstance(fv, bool) or fv < 1:
        refuse("manifest.json: format_version is not a whole number")
        return res
    if fv > FORMAT_VERSION:
        refuse(f"the package was made by a newer BenchAnalyst (package format {fv}; this one reads format "
               f"{FORMAT_VERSION}{', BenchAnalyst ' + str(m.get('benchanalyst_version')) if m.get('benchanalyst_version') else ''}): "
               "update BenchAnalyst to import it")
        return res
    res["manifest"] = m
    # every file against its sha256 in the manifest
    files = m.get("files")
    if not isinstance(files, dict):
        refuse("manifest.json does not list the package's files with their sha256")
        return res
    for n, b in blobs.items():
        if n == "manifest.json":
            continue
        want = files.get(n)
        want = want.get("sha256") if isinstance(want, dict) else want
        if not isinstance(want, str):
            refuse(f"{n} is not listed in the manifest")
        elif hashlib.sha256(b).hexdigest() != want.lower():
            refuse(f"{n} does not match its sha256 in the manifest: it was changed after the package was made")
    for n in files:
        if n not in blobs:
            refuse(f"the manifest lists {str(n)[:60]!r}, which is not in the package")
    if refusals:
        return res
    # the manifest's own fields
    for k, lim in (("name", 200), ("description", 2000), ("author", 200), ("license", 60), ("created", 40),
                   ("benchanalyst_version", 40)):
        v = m.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > lim):
            refuse(f"manifest.json: {k} is not short text")
    if not isinstance(m.get("ops", []), list) or not all(isinstance(o, str) for o in m.get("ops", [])):
        refuse("manifest.json: ops is not a list of operation names")
    if not isinstance(m.get("assays", []), list):
        refuse("manifest.json: assays is not a list")
    if not isinstance(m.get("settings", {}), dict):
        refuse("manifest.json: settings is not an object")
    try:
        res["validation"] = clean_validation(m.get("validation") or [])
    except ValueError as e:
        refuse(f"manifest.json: {e}")
    res["environment"] = _check_environment(m.get("environment"), refuse)
    lic = m.get("license")
    if isinstance(lic, str) and lic not in LICENSES:
        note(f"License “{lic[:60]}” is not one of the usual ones ({', '.join(LICENSES)}): read its terms before reuse")
    elif not lic:
        note("The package names no license: ask the author before you share it further")
    if refusals:
        return res
    w = _json(blobs["workflow.json"], "workflow.json", refuse)
    if w is None:
        return res
    w = _check_workflow(w, refuse, note)
    if w is None or refusals:
        res["workflow"] = w
        return res
    if "figure_page.json" in blobs:
        page = _json(blobs["figure_page.json"], "figure_page.json", refuse)
        if page is not None and not isinstance(page, dict):
            refuse("figure_page.json is not an object")
        w["figure_page"] = page if isinstance(page, dict) else None
    if "thumbnail.png" in blobs and _check_thumbnail(blobs["thumbnail.png"], refuse):
        res["thumbnail"] = blobs["thumbnail.png"]
    # the manifest describes this workflow, and this BenchAnalyst has every operation it uses
    ops = recipe_ops(w.get("recipe"))
    if sorted(set(m.get("ops") or [])) != ops:
        refuse("the manifest's list of tool operations does not match the workflow's recipe")
    bad = unknown_ops(ops)
    if bad:
        refuse(f"the workflow uses tool operation{'s' if len(bad) > 1 else ''} this BenchAnalyst does not have: "
               f"{', '.join(bad[:6])}{' …' if len(bad) > 6 else ''}"
               f" (made with BenchAnalyst {m.get('benchanalyst_version') or 'unknown'}, this is {__version__}): "
               "update BenchAnalyst, or ask the author")
    if sorted((m.get("settings") or {}).items(), key=str) != sorted((json.loads(blobs["workflow.json"]).get("settings")
                                                                   or {}).items(), key=str):
        refuse("the manifest's pinned settings do not match the workflow's")
    mine, theirs = _version_tuple(__version__), _version_tuple(m.get("benchanalyst_version"))
    if theirs and mine and theirs > mine:
        note(f"Made with a newer BenchAnalyst ({m.get('benchanalyst_version')}; this is {__version__}). Every tool "
             "operation it uses is known here." if not bad else f"Made with a newer BenchAnalyst ({m.get('benchanalyst_version')}).")
    elif theirs:
        note(f"Made with BenchAnalyst {m.get('benchanalyst_version')}; this is {__version__}.")
    if ops and not bad:
        note(f"Uses {len(ops)} tool operation{'s, all' if len(ops) != 1 else ','} known here: {', '.join(ops)}.")
    env_here = environment_here(res.get("environment")) if not refusals else None
    if env_here:                               # what the environment it was made in needs that this computer lacks
        if env_here["missing"]:
            note("Needs what this computer does not have: " + ", ".join(env_here["missing"])
                 + (f" (install: {env_here['install']})" if env_here.get("install") else ""))
        if env_here["lock_sha256"] and not env_here["same_lock"]:
            note(f"Made with another environment (uv.lock {env_here['lock_sha256'][:12]}; this computer has "
                 f"{(env_here['lock_here'] or 'no lock')[:12]}): a replay checks the packages it used first.")
    if "flow" in (w.get("assays") or []) and not w.get("steps_pending"):
        problems = wf_mod.replay_problems((wf_mod.effective_recipe(w).get("flow") or {}).get("ops") or [])
        if problems:
            note("A replay without the model would fail: " + "; ".join(p["message"] for p in problems[:3]))
    # hidden characters removed; text aimed at the agent, long steps and custom code are warnings
    n_hidden = [0]

    def unhide(s, path, is_key):
        if not is_key and len(path) >= 2 and path[-2] == "custom" and path[-1] == "code":
            return s                            # code stays byte for byte (its sha256); hidden characters are shown
        new, n = clean_text(s)
        n_hidden[0] += n
        return new
    w = _walk(w, unhide)
    if n_hidden[0]:
        warnings.append({"field": "workflow", "index": None, "label": "Hidden characters",
                         "reasons": [f"{n_hidden[0]} hidden or control character{'s' if n_hidden[0] != 1 else ''} "
                                     "(zero-width, right-to-left override, …) removed"], "text": "", "marks": []})
    for field, idx, label, text in _text_fields(w, m):
        found = suspect(text)
        reasons = [why for why, _ in found]
        marks = sorted(mk for _, ms in found for mk in ms)
        if field == "steps" and len(text) > wf_mod.MAX_STEP:
            reasons.append(f"a long step ({len(text)} characters; a step edited here is at most {wf_mod.MAX_STEP})")
        if reasons:
            warnings.append({"field": field, "index": idx, "label": label, "reasons": reasons,
                             "text": text[:600], "marks": [mk for mk in marks if mk[1] <= 600]})
    if len(w.get("steps") or []) > 60:
        warnings.append({"field": "steps", "index": None, "label": "Steps", "reasons": [
            f"{len(w['steps'])} steps: more than an analysis usually has"], "text": "", "marks": []})
    custom = custom_blocks(w)
    for c in custom:
        if not c["ok"]:
            refuse(f"custom code at {c['where']} does not match its sha256 (it was changed after it was written)")
        if HIDDEN.search(c["code"]) or CONTROL.search(c["code"].replace("\x0c", "")):
            warnings.append({"field": "custom", "index": c["step"], "label": "Custom code", "reasons": [
                f"the code at {c['where']} contains hidden or control characters (they can make code read differently "
                "from how it runs); they are shown as ⟦U+…⟧ below"], "text": "", "marks": []})
    stripped = []
    w = _strip_approvals(w, stripped)
    if custom:
        warnings.append({"field": "custom", "index": None, "label": "Custom code", "reasons": [
            f"{len(custom)} custom code step{'s' if len(custom) != 1 else ''}: code that runs on your computer. It is not "
            "approved by importing" + ("; the approval it carried was dropped" if stripped else "")
            + ". Read it, and approve it explicitly before a run uses it."], "text": "", "marks": []})
    res["custom"] = custom
    if m.get("custom_steps") not in (None, len(custom)):
        refuse("the manifest's count of custom code steps does not match the workflow")
    res["workflow"] = w
    res["figure_page"] = w.get("figure_page")
    return res


# ------------------------------------------------------------------ import: the preview page and the import itself
def instructions(wf):
    """The text a guided run adds to the agent's instructions for this workflow (workflows.guided), with each step as
    its words: what the model will read."""
    w = dict(wf, steps=[step_text(s) for s in wf.get("steps") or []])
    try:
        return wf_mod.guided(w)[1].strip("\n")
    except Exception as e:  # noqa: BLE001 - a workflow the guided text cannot be made from: said, not raised
        return f"(the instructions could not be made from this workflow: {type(e).__name__})"


def preview(res):
    """What the import preview page shows, from inspect_package's result (JSON-safe)."""
    from . import settings as sett
    m, w = res.get("manifest") or {}, res.get("workflow") or {}
    steps_w = {}
    for x in res.get("warnings") or []:
        if x["field"] == "steps" and isinstance(x["index"], int):
            steps_w[x["index"]] = x
    custom_by_step = {c["step"]: c for c in res.get("custom") or [] if c.get("step") is not None}
    steps = [{"text": step_text(s), "warning": steps_w.get(i), "custom": bool(custom_by_step.get(i))}
             for i, s in enumerate(w.get("steps") or [])]
    page = w.get("figure_page")
    lic = m.get("license")
    params = []
    for p in w.get("parameters") or []:
        label = wf_mod.param_words(p) if p.get("kind") == "threshold" else (
            sett.BY_KEY[p["key"]].label if p["key"] in sett.BY_KEY else p.get("label") or p["key"])
        params.append({"key": p["key"], "kind": p["kind"], "label": label, "value": p.get("value"),
                       "words": sett.value_words(p["key"], p.get("value")) if p.get("kind") == "setting"
                       else str(p.get("value"))})
    pins = [{"key": k, "label": sett.BY_KEY[k].label if k in sett.BY_KEY else k, "words": sett.value_words(k, v)}
            for k, v in (w.get("settings") or {}).items()]
    return {"file": res.get("file"), "size": res.get("size"), "sha256": res.get("sha256"),
            "refusals": res.get("refusals") or [], "warnings": res.get("warnings") or [], "notes": res.get("notes") or [],
            "importable": not res.get("refusals"), "name": w.get("name") or m.get("name") or res.get("file"),
            "description": w.get("description") or "", "assays": w.get("assays") or m.get("assays") or [],
            "author": m.get("author"), "license": lic, "license_name": LICENSES.get(lic) if lic else None,
            "created": m.get("created"), "benchanalyst_version": m.get("benchanalyst_version"),
            "format_version": m.get("format_version"), "ops": m.get("ops") or [],
            "validation": res.get("validation") or [], "validation_status": "validated" if res.get("validation")
            else "not validated", "made_with_model": m.get("made_with_model"), "question": w.get("question"),
            "steps": steps, "steps_pending": bool(w.get("steps_pending")),
            "instructions": instructions(w) if w else "", "parameters": params, "settings": pins,
            "sheet_template": w.get("sheet_template") or "", "sheet_columns": w.get("sheet_columns") or [],
            "figure_page": {k: page.get(k) for k in ("summary", "left_out", "arrangement", "layout_template")}
            if isinstance(page, dict) else None,
            "thumbnail": ("data:image/png;base64," + base64.b64encode(res["thumbnail"]).decode())
            if res.get("thumbnail") else None,
            "environment": environment_here(res.get("environment")),
            "custom": [{"where": c["where"], "step": c["step"], "title": c["title"], "sha256": c["sha256"], "ok": c["ok"],
                        "code": CONTROL.sub(_visible, HIDDEN.sub(_visible, c["code"].replace("\r\n", "\n")))}
                       for c in res.get("custom") or []]}


def _visible(m):
    return f"⟦U+{ord(m.group(0)):04X}⟧"


def provenance(wf):
    """'imported from <author> · <file> · <date>' for an imported workflow, else ''."""
    imp = (wf.get("source") or {}).get("imported") or {}
    if not imp:
        return ""
    when = time.strftime("%Y-%m-%d", time.localtime(imp.get("t") or 0)) if imp.get("t") else ""
    return " · ".join(x for x in (f"imported from {imp.get('author') or 'an unnamed author'}", imp.get("file"), when) if x)


def unique_name(workflows, base, extra_dirs=()):
    names = {str(w["name"]).lower() for w in workflows.list(extra_dirs)}
    nm, n = base, 2
    while workflows._taken(wf_mod.slugify(nm), extra_dirs) or nm.lower() in names:
        nm, n = f"{base[:wf_mod.MAX_NAME - 4]} {n}", n + 1
    return nm


def import_package(workflows, data, *, file_name="package.bawf", name=None, extra_dirs=(), source=None):
    """Save a checked package as a new workflow of this lab (a unique name and slug), flagged "imported - review before
    first run". Refused packages raise PackageRefused. Nothing runs. Returns the workflow."""
    res = inspect_package(data, file_name)
    if res["refusals"]:
        raise PackageRefused(res["refusals"])
    w, m = res["workflow"], res["manifest"]
    base = wf_mod._clean_name(name or w.get("name"))
    taken = {str(x["name"]).lower() for x in workflows.list(extra_dirs)}
    if name and (base.lower() in taken or workflows._taken(wf_mod.slugify(base), extra_dirs)):
        raise wf_mod.WorkflowError(f"a workflow called “{base}” exists: choose another name")
    nm = unique_name(workflows, base, extra_dirs)
    now = time.time()
    imp = {"author": m.get("author"), "file": res["file"], "t": round(now, 1), "package_created": m.get("created"),
           "license": m.get("license"), "sha256": res["sha256"], "benchanalyst_version": m.get("benchanalyst_version"),
           "validation": res.get("validation") or [], "custom_steps": len(res["custom"]), "review_pending": True,
           "warnings": len(res["warnings"]), **({"from": source} if source else {})}
    wf = wf_mod.upgrade({**w, "version": wf_mod.WF_VERSION, "name": nm, "slug": wf_mod.slugify(nm), "created": now,
                         "updated": now, "source": {"imported": imp}})
    menv = res.get("environment")
    if menv:                                    # its replays are checked against the environment it was made in
        wf["environment"] = {"lock_sha256": menv.get("lock_sha256"), "installed_sha256": menv.get("installed_sha256"),
                             "python": menv.get("python"), "benchanalyst": menv.get("benchanalyst_commit"),
                             "backends": menv.get("backends") or {}, "packages": menv.get("packages") or {}}
    what = [f"Imported from {m.get('author') or 'an unnamed author'} · {res['file']}"
            + (f" (named “{w.get('name')}” in the package)" if nm != w.get("name") else "")]
    if res["custom"]:
        what.append(f"{len(res['custom'])} custom code step{'s' if len(res['custom']) != 1 else ''}: not approved")
    wf["updates"] = [wf_mod._entry(["import"], what)]
    wf_mod._write(workflows.dir / f"{wf['slug']}.json", wf)
    return wf


def review_pending(wf):
    imp = ((wf or {}).get("source") or {}).get("imported") or {}
    return bool(imp.get("review_pending"))


def first_run_banner(wf):
    """What the first run of an imported workflow shows above its stages (focus.json "imported"), or None."""
    if not review_pending(wf):
        return None
    imp = wf["source"]["imported"]
    return {"name": wf.get("name"), "slug": wf.get("slug"), "provenance": provenance(wf), "author": imp.get("author"),
            "file": imp.get("file"), "steps": [step_text(s) for s in wf.get("steps") or []],
            "custom_steps": imp.get("custom_steps") or 0, "steps_pending": bool(wf.get("steps_pending"))}


def note_first_run(workflows, wf, run_id, extra_dirs=()):
    """The first run of an imported workflow started: its review flag is cleared (the run shows the banner), with an
    entry in the workflow's history. Returns True when it was the first run."""
    if not review_pending(wf):
        return False
    try:
        p = workflows.path(wf["slug"], extra_dirs)
        cur = wf_mod.upgrade(json.loads(p.read_text()))
    except (wf_mod.WorkflowError, OSError, json.JSONDecodeError):
        return False
    if not review_pending(cur):
        return False
    src = dict(cur.get("source") or {})
    src["imported"] = {**src["imported"], "review_pending": False, "first_run": run_id, "first_run_t": round(time.time(), 1)}
    workflows._commit(p, cur, dict(cur, source=src), wf_mod._entry(["first_run"], [f"First run after import: {run_id} "
                                                                                    "(its steps shown in a banner)"],
                                                                   run=run_id))
    return True
