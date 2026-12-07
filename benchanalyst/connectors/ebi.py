"""EMBL-EBI databases: ArrayExpress and the BioImage Archive (both in BioStudies), ENA (read metadata), PRIDE
(proteomics), the Single Cell Expression Atlas."""

import re

from . import http
from .base import Connector, clean, file, listing, record, register

BST = "https://www.ebi.ac.uk/biostudies/api/v1"


def _attrs(lst):
    out = {}
    for a in lst or []:
        out.setdefault(a.get("name"), a.get("value"))
    return out


class _BioStudies(Connector):
    collection = ""

    def search(self, q, n=10):
        d = http.get_json(f"{BST}/{self.collection}/search", {"query": q, "pageSize": n})
        hits = [record(self.name, h.get("accession"), title=clean(h.get("title")), date=h.get("release_date"),
                       authors=h.get("author"), n_files=h.get("files"),
                       url=f"https://www.ebi.ac.uk/biostudies/{self.collection}/studies/{h.get('accession')}",
                       description=clean(h.get("content"), 400))
                for h in d.get("hits") or []]
        return {"total": d.get("totalHits"), "hits": hits}

    def get(self, accession):
        d = http.get_json(f"{BST}/studies/{accession}")
        top, sec = _attrs(d.get("attributes")), _attrs((d.get("section") or {}).get("attributes"))
        info = http.get_json(f"{BST}/studies/{accession}/info")
        links = []
        for sub in (d.get("section") or {}).get("subsections") or []:
            for item in (sub if isinstance(sub, list) else [sub]):
                a = _attrs(item.get("attributes")) if isinstance(item, dict) else {}
                if a.get("DOI") or a.get("PubMed ID"):
                    links.append(a)
        pub = links[0] if links else {}
        return record(self.name, accession, title=clean(top.get("Title") or sec.get("Title")),
                      description=clean(sec.get("Description"), 1200), organism=sec.get("Organism"),
                      date=top.get("ReleaseDate"), doi=pub.get("DOI"), pmid=pub.get("PubMed ID"),
                      license=sec.get("License") or top.get("License"),
                      url=f"https://www.ebi.ac.uk/biostudies/{self.collection}/studies/{accession}",
                      n_files=info.get("files"), access="open" if info.get("isPublic", True) else "controlled",
                      extra={"study_type": sec.get("Study type"), "http": info.get("httpLink")})

    def files(self, accession):
        info = http.get_json(f"{BST}/studies/{accession}/info")
        base = (info.get("httpLink") or "").rstrip("/")
        d = http.get_json(f"{BST}/files/{accession}", {"start": 0, "length": 500})
        out = []
        for f in d.get("data") or []:
            if str(f.get("isDirectory")).lower() == "true":
                continue
            path = f.get("path") or f.get("Name")
            out.append(file(path, f"{base}/Files/{path}", f.get("Size"),
                            note=" · ".join(x for x in (f.get("Description"), f.get("Section")) if x) or None))
        return out


@register
class ArrayExpress(_BioStudies):
    name, label, collection = "arrayexpress", "ArrayExpress (BioStudies)", "arrayexpress"
    assays = ("scrna", "bulk RNA-seq", "arrays")
    home = "https://www.ebi.ac.uk/biostudies/arrayexpress"
    patterns = (r"\b(E-[A-Z]{4}-\d+)\b",)


@register
class BioImageArchive(_BioStudies):
    name, label, collection = "bioimage", "BioImage Archive", "BioImages"
    assays = ("images",)
    home = "https://www.ebi.ac.uk/bioimage-archive/"
    patterns = (r"\b(S-BIAD\d+|S-BSST\d+|S-BIAP\d+)\b",)


@register
class ENA(Connector):
    name, label = "ena", "ENA (European Nucleotide Archive)"
    assays = ("reads",)
    home = "https://www.ebi.ac.uk/ena"
    patterns = (r"\b(PRJ[EDN][AB]\d+|[ESD]RP\d{6,})\b",)

    def search(self, q, n=10):
        d = http.get_json("https://www.ebi.ac.uk/ebisearch/ws/rest/project",          # EBI Search over ENA projects
                          {"query": q, "format": "json", "size": n, "fields": "name,description"})
        hits = []
        for e in d.get("entries") or []:
            f = e.get("fields") or {}
            hits.append(record("ena", e.get("acc") or e.get("id"), title=clean((f.get("name") or [""])[0]),
                               description=clean((f.get("description") or [""])[0], 400),
                               url=f"https://www.ebi.ac.uk/ena/browser/view/{e.get('acc') or e.get('id')}"))
        return {"total": d.get("hitCount"), "hits": hits}

    def get(self, accession):
        d = http.get_json("https://www.ebi.ac.uk/ena/portal/api/search",
                          {"result": "study", "query": f"study_accession={accession} OR secondary_study_accession={accession}",
                           "fields": "study_accession,study_title,study_description,first_public,scientific_name",
                           "format": "json", "limit": 1})
        h = (d or [{}])[0]
        return record("ena", h.get("study_accession") or accession, title=clean(h.get("study_title")),
                      description=clean(h.get("study_description"), 1200), date=h.get("first_public"),
                      organism=h.get("scientific_name"), assays=["reads"],
                      url=f"https://www.ebi.ac.uk/ena/browser/view/{accession}",
                      extra={"note": "raw sequencing reads (FASTQ): BenchAnalyst analyzes count matrices, not reads"})

    def files(self, accession):
        d = http.get_json("https://www.ebi.ac.uk/ena/portal/api/filereport",
                          {"accession": accession, "result": "read_run", "format": "json", "limit": 500,
                           "fields": "run_accession,fastq_ftp,fastq_bytes,fastq_md5,submitted_ftp,submitted_bytes,"
                                     "submitted_md5,sample_title"})
        out = []
        for r in d or []:
            kind = "fastq" if r.get("fastq_ftp") else "submitted"          # some studies hold only BAMs
            urls = (r.get(f"{kind}_ftp") or "").split(";")
            sizes = (r.get(f"{kind}_bytes") or "").split(";")
            md5s = (r.get(f"{kind}_md5") or "").split(";")
            for i, u in enumerate(u for u in urls if u):
                out.append(file(u.rsplit("/", 1)[-1], "https://" + u, sizes[i] if i < len(sizes) and sizes[i] else None,
                                md5=md5s[i] if i < len(md5s) and md5s[i] else None, note=r.get("sample_title")))
        return out


@register
class PRIDE(Connector):
    name, label = "pride", "PRIDE (proteomics)"
    assays = ("proteomics",)
    home = "https://www.ebi.ac.uk/pride/"
    patterns = (r"\b(PXD\d{6})\b",)
    API = "https://www.ebi.ac.uk/pride/ws/archive/v2"

    def _rec(self, h):
        refs = h.get("references") or []
        return record("pride", h.get("accession"), title=clean(h.get("title")),
                      description=clean(h.get("projectDescription"), 1200),
                      date=h.get("publicationDate") or h.get("submissionDate"),
                      doi=(refs[0].get("doi") if refs and isinstance(refs[0], dict) else None),
                      pmid=str(refs[0].get("pubmedID")) if refs and isinstance(refs[0], dict) and refs[0].get("pubmedID") else None,
                      organism=", ".join(o.get("name", "") if isinstance(o, dict) else str(o) for o in (h.get("organisms") or [])[:2]) or None,
                      url=f"https://www.ebi.ac.uk/pride/archive/projects/{h.get('accession')}", assays=["proteomics"],
                      extra={"note": "mass spectrometry: BenchAnalyst lists these files but does not analyze them"})

    def search(self, q, n=10):
        d = http.get_json(f"{self.API}/search/projects", {"keyword": q, "pageSize": n})
        items = d if isinstance(d, list) else ((d.get("_embedded") or {}).get("compactprojects") or [])
        return {"total": None, "hits": [self._rec(h) for h in items]}

    def get(self, accession):
        return self._rec(http.get_json(f"{self.API}/projects/{accession}"))

    def files(self, accession):
        d = http.get_json(f"{self.API}/projects/{accession}/files", {"pageSize": 500})
        items = d if isinstance(d, list) else ((d.get("_embedded") or {}).get("files") or [])
        out = []
        for f in items:
            loc = {x.get("name"): x.get("value") for x in f.get("publicFileLocations") or []}
            url = loc.get("FTP Protocol") or next(iter(loc.values()), None)
            if url and url.startswith("ftp://"):
                url = "https://" + url[len("ftp://"):]
            out.append(file(f.get("fileName"), url, f.get("fileSizeBytes"),
                            md5=f.get("checksum") if len(str(f.get("checksum") or "")) == 32 else None,
                            note=(f.get("fileCategory") or {}).get("value"), exact=False))   # PRIDE's sizes can differ
        return out


@register
class SingleCellAtlas(Connector):
    name, label = "scea", "Single Cell Expression Atlas (EBI)"
    assays = ("scrna",)
    home = "https://www.ebi.ac.uk/gxa/sc/"
    patterns = (r"gxa/sc/experiments/(E-[A-Z]+-\d+)",)

    def _all(self):
        return http.get_json("https://www.ebi.ac.uk/gxa/sc/json/experiments", cache_s=86400).get("experiments") or []

    def _rec(self, e):
        acc = e.get("experimentAccession")
        return record("scea", acc, title=clean(e.get("experimentDescription")), organism=e.get("species"),
                      date=e.get("lastUpdate"), url=f"https://www.ebi.ac.uk/gxa/sc/experiments/{acc}",
                      assays=["scrna"], extra={"cells": e.get("numberOfAssays"), "technology": e.get("technologyType"),
                                               "projects": e.get("experimentProjects")})

    def search(self, q, n=10):
        words = [w for w in re.findall(r"[\w'-]+", q.lower()) if len(w) > 1]
        hits = [self._rec(e) for e in self._all()
                if all(w in " ".join(str(v) for v in e.values()).lower() for w in words)]
        return {"total": len(hits), "hits": hits[:n]}

    def get(self, accession):
        for e in self._all():
            if e.get("experimentAccession") == accession:
                return self._rec(e)
        raise http.NetError(f"the Single Cell Expression Atlas has no experiment {accession}")

    def files(self, accession):
        """The experiment's bulk folder (its .project.h5ad, cell metadata, clusters), else the zip downloads."""
        folder = f"https://ftp.ebi.ac.uk/pub/databases/microarray/data/atlas/sc_experiments/{accession}/"
        out = []
        try:
            page = http.get_text(folder)
            for name, size in listing(page):
                note = "AnnData of the whole experiment (counts, cell metadata, clusters)" if name.endswith(".project.h5ad") else None
                out.append(file(name, folder + name, size, note=note, exact=False))
        except http.NetError:
            out = []
        if out:
            out.sort(key=lambda f: (not f["name"].endswith(".project.h5ad"), f["name"]))
            return out
        base = f"https://www.ebi.ac.uk/gxa/sc/experiment/{accession}/download/zip?fileType="
        return [file(f"{accession}-{k}.zip", base + k, None, note=w, exact=False) for k, w in (
            ("quantification-raw", "raw counts (Matrix Market)"), ("normalised", "normalized expression"),
            ("experiment-metadata", "sample and cell metadata"), ("marker-genes", "marker genes"))]
