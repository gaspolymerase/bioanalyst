"""⌘K search (desktop/ui/omnibox.js): projects, experiments, analyses and samples by name, and words in a sheet.

Read only. Names come from the tree (`/api/tree`) and the library; samples from the first column of each run's
summary.csv (subject, sample, animal…); sheets from each run's sheet.md. A run's samples and sheet are read once and
kept while its files keep their modification times, so a keystroke reads nothing that did not change.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from fastapi import Query

RUN_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")
PER_KIND = 8                 # rows per kind: the palette shows a screenful, more words narrow it
MAX_SAMPLES = 2000           # rows read from one summary.csv
MAX_SHEET = 64 * 1024        # bytes read from one sheet.md


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return -1.0


def _samples(text: str) -> list[str]:
    """The first column's values: the samples (subjects, animals, wells) a summary has one row each for."""
    out, seen = [], set()
    for i, row in enumerate(csv.reader(io.StringIO(text))):
        if i == 0 or not row:
            continue
        if i > MAX_SAMPLES:
            break
        v = row[0].strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _snippet(text: str, at: int, n: int) -> str:
    a, b = max(0, at - 40), min(len(text), at + n + 60)
    s = " ".join(text[a:b].split())
    return ("…" if a else "") + s + ("…" if b < len(text) else "")


class RunIndex:
    """Each run's samples and sheet text, read again only when the file changed."""

    def __init__(self, runs: Path):
        self.runs = runs
        self.cache: dict[str, tuple[float, float, list[str], str]] = {}

    def entries(self):
        if not self.runs.is_dir():
            return
        for d in self.runs.iterdir():
            if not RUN_ID.match(d.name):
                continue
            summ, sheet = d / "summary.csv", d / "sheet.md"
            key = (_mtime(summ), _mtime(sheet))
            hit = self.cache.get(d.name)
            if hit is None or hit[:2] != key:
                samples = _samples(summ.read_text(errors="replace")) if key[0] >= 0 else []
                text = ""
                if key[1] >= 0:
                    with open(sheet, "rb") as f:
                        text = f.read(MAX_SHEET).decode("utf-8", "replace")
                hit = (*key, samples, text)
                self.cache[d.name] = hit
            yield d.name, hit[2], hit[3]


def href_of(a: dict) -> str:
    """Where a tree row opens (app.js analysisHref): its newest run, else its experiment."""
    if a.get("latest"):
        return f"#/run/{a['latest']}"
    if a.get("experiment"):
        return f"#/exp/{a['experiment']}"
    return "#/"


def search(q: str, tree: dict, experiments: list[dict], index: RunIndex) -> list[dict]:
    """Rows for the palette, by kind: project, analysis, experiment, sample, sheet. Every word must match."""
    words = [w for w in q.lower().split() if w]
    if not words:
        return []
    hit = lambda s: all(w in s.lower() for w in words)   # noqa: E731
    out: list[dict] = []

    projects = tree.get("projects", [])
    out += [{"type": "project", "label": p["name"], "sublabel": f"{len(p.get('analyses', []))} analyses",
             "href": f"#/project/{p['id']}"} for p in projects if hit(p["name"])][:PER_KIND]

    rows = [(a, None) for a in tree.get("inbox", [])] + [(a, p["name"]) for p in projects for a in p.get("analyses", [])]
    titles: dict[str, str] = {}
    for a, where in rows:
        for r in a.get("runs", []):
            titles[r] = a["name"]
    shown_exp = {a.get("experiment") for a, _ in rows if hit(a["name"])}
    out += [{"type": "analysis", "label": a["name"], "assay": a.get("assay"), "href": href_of(a),
             "sublabel": " · ".join(x for x in (where or "Inbox", a.get("assay") or "", a.get("status") or "") if x)}
            for a, where in rows if hit(a["name"])][:PER_KIND]

    # experiments with no analysis row yet (a folder the library found): the tree does not list them
    out += [{"type": "experiment", "label": e["name"], "sublabel": e.get("relpath") or "", "href": f"#/exp/{e['id']}"}
            for e in experiments if e["id"] not in shown_exp and hit(e.get("relpath", "") + " " + e["name"])][:PER_KIND]

    # in a sheet's prose a word counts where a word starts: "m1" finds "m1 to m4", not "SM1331" or "BAM15"
    starts = [re.compile(r"(?<![0-9a-z])" + re.escape(w)) for w in words]
    shown = {r["href"] for r in out}
    samples, sheets = [], []
    for rid, names, text in index.entries():
        title = titles.get(rid)
        if title is None:           # a run no analysis shows (deleted from the tree): not offered
            continue
        n = len(samples)
        for s in names:
            if hit(s):
                samples.append({"type": "sample", "label": s, "sublabel": f"in {title}", "href": f"#/run/{rid}",
                                "exact": s.lower() == q.strip().lower(), "run": rid})
        low = text.lower()
        if text and len(samples) == n and f"#/run/{rid}" not in shown and all(rx.search(low) for rx in starts):
            at = starts[0].search(low).start()
            sheets.append({"type": "sheet", "label": title, "sublabel": _snippet(text, at, len(words[0])),
                           "href": f"#/run/{rid}", "run": rid})
    samples.sort(key=lambda r: (not r["exact"], r["label"].lower(), r["run"]), reverse=False)
    out += samples[:PER_KIND]
    sheets.sort(key=lambda r: r["run"], reverse=True)          # newest first (run ids start with the date)
    out += sheets[:PER_KIND]
    for r in out:
        r.pop("exact", None)
        r.pop("run", None)
    return out


def register(app, *, home: Path, tree, library):
    index = RunIndex(Path(home) / "runs")

    @app.get("/api/search")
    def api_search(q: str = Query("", max_length=200)):
        if not q.strip():
            return {"ok": True, "results": []}
        return {"ok": True, "results": search(q, tree(), library.experiments(), index)}
