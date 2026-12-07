"""Connectors to public databases: find papers and public datasets, and bring a dataset into the lab's data library
with its provenance, so it can be analyzed (or a paper reproduced) like the lab's own data.

Only public metadata and files come in; the requests carry the scientist's search words or accession numbers and
nothing else (connectors/http.py). Each fetched dataset is a folder `<root>/<db>_<accession>/` holding the files, a
SOURCE.json (database, accession, paper, licence, every file's URL, size and checksums, when) and, if it has none,
an experiment.md that cites the source, so the library lists it as an experiment.

    databases() -> [{name, label, kinds, assays, can_search, home}]
    search(q, dbs=None, n=8) -> {db: {total, hits} | {error}}        (the databases in parallel)
    resolve(text) -> [(db, accession)]                                 (any accession, DOI or URL found in text)
    get(db, accession) -> record        files(db, accession) -> [file]
    fetch(db, accession, root, names=None, max_bytes=..., progress=None) -> {folder, files, source}
"""

import json
import re
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import ebi, http, imaging, literature, repositories  # noqa: F401  (register the connectors)
from .base import REGISTRY, assay_of

DEFAULT_MAX_BYTES = 8 * 1024 ** 3        # one fetch; larger needs an explicit limit
CONTROLLED = (                           # accessions BenchAnalyst can name but not fetch (access must be requested)
    (r"\b(EGA[SD]\d{11})\b", "EGA (European Genome-phenome Archive): controlled access, request it from the data access committee"),
    (r"\b(phs\d{6}(?:\.v\d+\.p\d+)?)\b", "dbGaP: controlled access, request it through dbGaP"),
)


def databases():
    return [{"name": c.name, "label": c.label, "kinds": list(c.kinds), "assays": list(c.assays),
             "can_search": c.can_search, "home": c.home} for c in REGISTRY.values()]


def connector(name):
    if name not in REGISTRY:
        raise KeyError(f"no database {name!r}; known: {sorted(REGISTRY)}")
    return REGISTRY[name]


def search(q, dbs=None, n=8, timeout=60):
    names = [d for d in (dbs or [c.name for c in REGISTRY.values() if c.can_search and not c.slow]) if d in REGISTRY]

    def one(name):
        try:
            return name, REGISTRY[name].search(q, n)
        except (http.NetError, KeyError, ValueError, TypeError) as e:
            return name, {"error": str(e)[:300], "hits": []}
    with ThreadPoolExecutor(max_workers=min(8, len(names) or 1)) as ex:
        return dict(ex.map(one, names))


def resolve(text):
    """Every database record named in a text (an accession, a DOI or a database URL), in the order found; controlled-
    access accessions come back with db "controlled" and the note as the accession's description."""
    out, seen = [], set()
    s = str(text or "")
    order = ["cellxgene", "geo", "arrayexpress", "bioimage", "biostudies", "ena", "pride", "zenodo", "figshare", "idr",
             "flowrepository", "immport", "scea", "hca", "europepmc", "pubmed", "biorxiv", "crossref"]
    for name in order:
        c = REGISTRY.get(name)
        if c is None:
            continue
        for pat in c.patterns:
            for m in re.finditer(pat, s, re.I):
                acc = m.group(1).rstrip(".,;)")
                key = (name, acc.lower())
                if key not in seen and not (name == "crossref" and any(a.lower() == acc.lower() for _, a in out)):
                    seen.add(key)
                    out.append((name, acc))
    for pat, note in CONTROLLED:
        for m in re.finditer(pat, s):
            if ("controlled", m.group(1)) not in seen:
                seen.add(("controlled", m.group(1)))
                out.append(("controlled", m.group(1)))
    return out


def controlled_note(acc):
    for pat, note in CONTROLLED:
        if re.search(pat, acc):
            return note
    return "controlled access"


def get(db, accession):
    return connector(db).get(accession)


def files(db, accession):
    return connector(db).files(accession)


def _safe_extract(tar_path, dest):
    """Unpack a tar archive from a database without letting a member escape the folder."""
    dest = Path(dest).resolve()
    with tarfile.open(tar_path) as tf:
        members = []
        for m in tf.getmembers():
            target = (dest / m.name).resolve()
            if not str(target).startswith(str(dest)) or m.issym() or m.islnk():
                continue
            members.append(m)
        tf.extractall(dest, members=members)
    return [m.name for m in members if m.isfile()]


def fetch(db, accession, root, names=None, max_bytes=DEFAULT_MAX_BYTES, progress=None, extract=True):
    """Download a public record's files (all, or the ones named) into <root>/<db>_<accession>/ with SOURCE.json."""
    c = connector(db)
    rec = c.get(accession)
    if rec.get("access") not in (None, "open"):
        raise http.NetError(f"{c.label} {accession} is not open access ({rec.get('access')}); request it from the database")
    fl = c.files(accession)
    if names:
        want = set(names)
        fl = [f for f in fl if f["name"] in want or (f.get("dataset_id") in want)]
        missing = want - {f["name"] for f in fl} - {f.get("dataset_id") for f in fl}
        if missing:
            raise http.NetError(f"{c.label} {accession} has no file(s) {sorted(missing)}")
    if not fl:
        raise http.NetError(f"{c.label} {accession} lists no downloadable files")
    total = sum(f["size"] or 0 for f in fl)
    if max_bytes and total > max_bytes:
        raise http.NetError(f"these files are {total / 1e9:.1f} GB, more than the {max_bytes / 1e9:.1f} GB allowed; "
                            "choose fewer files or raise the limit")
    folder = Path(root).expanduser() / re.sub(r"[^\w.-]+", "_", f"{db}_{rec['accession']}")
    folder.mkdir(parents=True, exist_ok=True)
    got = []
    done = 0
    for f in fl:
        dest = folder / f["name"]
        if dest.exists() and f["size"] and dest.stat().st_size == f["size"] and f.get("exact_size", True):
            got.append({**f, "path": str(dest), "skipped": "already here"})
            done += f["size"]
            continue

        def prog(n, tot, _base=done, _name=f["name"]):
            if progress:
                progress({"file": _name, "bytes": _base + n, "total": total or None})
        size = f["size"] if f.get("exact_size", True) else None
        r = http.download(f["url"], dest, size=size, md5=f.get("md5"), sha256=f.get("sha256"), progress=prog,
                          max_bytes=max_bytes)
        done += r["size"]
        entry = {**f, "path": str(dest), "size": r["size"], "md5": r["md5"], "sha256": r["sha256"]}
        if extract and re.search(r"\.(tar|tar\.gz|tgz)$", f["name"], re.I):
            sub = folder / re.sub(r"\.(tar|tar\.gz|tgz)$", "", f["name"], flags=re.I)
            sub.mkdir(exist_ok=True)
            entry["extracted"] = _safe_extract(dest, sub)[:200]
        got.append(entry)
    source = {"database": c.label, "db": db, "accession": rec["accession"], "title": rec.get("title"),
              "url": rec.get("url"), "doi": rec.get("doi"), "pmid": rec.get("pmid"), "journal": rec.get("journal"),
              "license": rec.get("license"), "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "files": [{k: g.get(k) for k in ("name", "url", "size", "md5", "sha256", "dataset_id", "extracted")}
                        for g in got]}
    (folder / "SOURCE.json").write_text(json.dumps(source, indent=1))
    sheet = folder / "experiment.md"
    if not sheet.exists():
        cite = " · ".join(x for x in (rec.get("journal"), rec.get("date"), f"doi:{rec['doi']}" if rec.get("doi") else None) if x)
        sheet.write_text(f"# {rec.get('title') or rec['accession']}\n\nPublic data: {c.label} {rec['accession']} "
                         f"({rec.get('url') or ''}){f'; {cite}' if cite else ''}. Licence: {rec.get('license') or 'see the source'}.\n\n"
                         "Describe the question, the samples and their conditions here before analyzing.\n")
    return {"folder": str(folder), "files": got, "source": source,
            "assays": sorted({assay_of(g["name"]) for g in got if assay_of(g["name"])})}
