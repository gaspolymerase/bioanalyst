"""Data repositories: GEO, CELLxGENE Discover, Zenodo, Figshare (more in ebi.py and imaging.py)."""

import html
import re

from . import http
from .base import Connector, clean, file, listing, record, register

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
CXG = "https://api.cellxgene.cziscience.com/curation/v1"


def _norm_doi(d):
    d = str(d or "").strip().lower()
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", d)


# ------------------------------------------------------------------ GEO
SIZE_UNITS = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}


def _geo_size(s):
    m = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?)B?\s*", s or "", re.I)
    return int(float(m.group(1)) * SIZE_UNITS[m.group(2).upper()]) if m else None


@register
class GEO(Connector):
    name, label = "geo", "GEO (NCBI Gene Expression Omnibus)"
    assays = ("scrna", "bulk RNA-seq", "arrays")
    home = "https://www.ncbi.nlm.nih.gov/geo/"
    patterns = (r"\b(GSE\d{3,8})\b",)

    def _summ(self, ids):
        if not ids:
            return []
        d = http.get_json(f"{EUTILS}/esummary.fcgi", {"db": "gds", "id": ",".join(ids), "retmode": "json",
                                                     "tool": "benchanalyst"})
        res = d.get("result") or {}
        out = []
        for i in ids:
            s = res.get(i) or {}
            acc = s.get("accession")
            if not acc:
                continue
            pm = s.get("pubmedids") or []
            out.append(record("geo", acc, title=clean(s.get("title")), description=clean(s.get("summary"), 1200),
                              organism=s.get("taxon"), date=s.get("pdat"), pmid=str(pm[0]) if pm else None,
                              url=f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={acc}",
                              extra={"type": s.get("gdstype"), "n_samples": s.get("n_samples"),
                                     "supplementary": s.get("suppfile"), "ftp": s.get("ftplink")}))
        return out

    def search(self, q, n=10):
        d = http.get_json(f"{EUTILS}/esearch.fcgi", {"db": "gds", "term": f"({q}) AND gse[Entry Type]",
                                                    "retmode": "json", "retmax": n, "tool": "benchanalyst"})
        er = d.get("esearchresult") or {}
        return {"total": int(er.get("count") or 0), "hits": self._summ(er.get("idlist") or [])}

    def get(self, accession):
        acc = accession.upper()
        d = http.get_json(f"{EUTILS}/esearch.fcgi", {"db": "gds", "term": f"{acc}[Accession] AND gse[Entry Type]",
                                                    "retmode": "json", "tool": "benchanalyst"})
        got = self._summ((d.get("esearchresult") or {}).get("idlist") or [])
        got = [r for r in got if r["accession"] == acc] or got
        if not got:
            raise http.NetError(f"GEO has no series {acc}")
        return got[0]

    def files(self, accession):
        acc = accession.upper()
        stub = acc[:-3] + "nnn" if len(acc) > 6 else "GSEnnn"
        url = f"https://ftp.ncbi.nlm.nih.gov/geo/series/{stub}/{acc}/suppl/"
        out = []
        try:
            page = http.get_text(url)
            for name, size in listing(page):
                out.append(file(name, url + name, size, note="size from the GEO listing (rounded)", exact=False))
        except http.NetError as e:
            if "404" in str(e):
                return []
            if "403" not in str(e):
                raise
        if not out:       # one of NCBI's servers refuses folder listings: the series' own record names its files
            soft = http.get_text("https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi",
                                 {"acc": acc, "targ": "self", "form": "text", "view": "brief"})
            for m in re.finditer(r"^!Series_supplementary_file = (\S+)", soft, re.M):
                u = m.group(1).replace("ftp://", "https://", 1)
                if u.endswith("/"):
                    continue
                out.append(file(u.rsplit("/", 1)[-1], u, None, note="size known when downloaded", exact=False))
        return out


# ------------------------------------------------------------------ CELLxGENE Discover
def _labels(x):
    return [d.get("label") for d in (x or []) if isinstance(d, dict) and d.get("label")]


@register
class CellxGene(Connector):
    name, label = "cellxgene", "CELLxGENE Discover"
    assays = ("scrna",)
    home = "https://cellxgene.cziscience.com"
    patterns = (r"cellxgene\.cziscience\.com/collections/([0-9a-f-]{36})",
                r"cellxgene\.cziscience\.com/e/([0-9a-f-]{36})(?:\.cxg)?",
                r"datasets\.cellxgene\.cziscience\.com/([0-9a-f-]{36})\.h5ad")

    def collections(self):
        return http.get_json(f"{CXG}/collections", cache_s=86400, timeout=120)

    def datasets(self):
        return http.get_json(f"{CXG}/datasets", cache_s=86400, timeout=180)

    def _coll_rec(self, c, datasets=None):
        pm = c.get("publisher_metadata") or {}
        ds = datasets if datasets is not None else (c.get("datasets") or [])
        cells = sum(d.get("cell_count") or 0 for d in ds)
        return record("cellxgene", c.get("collection_id"), title=clean(c.get("name")),
                      description=clean(c.get("description"), 1200), doi=_norm_doi(c.get("doi")) or None,
                      journal=pm.get("journal"), date=str(pm.get("published_year") or "") or None,
                      authors=", ".join(f"{a.get('given', '')} {a.get('family', '')}".strip()
                                        for a in (pm.get("authors") or [])[:6]) or None,
                      url=f"https://cellxgene.cziscience.com/collections/{c.get('collection_id')}",
                      assays=["scrna"], n_files=len(ds) or None, license="CC BY 4.0",
                      extra={"cells": cells or None, "n_datasets": len(ds) or None,
                             "datasets": [self._ds_brief(d) for d in ds][:60]})

    @staticmethod
    def _ds_brief(d):
        return {"dataset_id": d.get("dataset_id"), "title": d.get("title"), "cells": d.get("cell_count"),
                "tissue": _labels(d.get("tissue"))[:4], "disease": _labels(d.get("disease"))[:3],
                "assay": _labels(d.get("assay"))[:2], "organism": _labels(d.get("organism"))[:1],
                "cell_types": len(d.get("cell_type") or []), "donors": len(d.get("donor_id") or [])}

    def search(self, q, n=10):
        words = [w for w in re.findall(r"[\w'-]+", q.lower()) if len(w) > 1]
        by_coll = {}
        for d in self.datasets():
            text = " ".join([str(d.get("title") or ""), " ".join(_labels(d.get("tissue"))),
                             " ".join(_labels(d.get("disease"))), " ".join(_labels(d.get("assay"))),
                             " ".join(_labels(d.get("organism"))), str(d.get("collection_name") or "")]).lower()
            by_coll.setdefault(d.get("collection_id"), []).append((d, text))
        hits = []
        for c in self.collections():
            ds = by_coll.get(c.get("collection_id"), [])
            pm = c.get("publisher_metadata") or {}
            text = " ".join([str(c.get("name") or ""), str(c.get("doi") or ""), str(pm.get("journal") or ""),
                             str(c.get("description") or "")[:600]] + [t for _, t in ds]).lower()
            if all(w in text for w in words):
                hits.append(self._coll_rec(c, [d for d, _ in ds]))
        hits.sort(key=lambda r: (r["date"] or "", r["extra"].get("cells") or 0), reverse=True)   # newest first
        return {"total": len(hits), "hits": hits[:n]}

    def by_doi(self, doi):
        want = _norm_doi(doi)
        return [self._coll_rec(c) for c in self.collections() if _norm_doi(c.get("doi")) == want]

    def get(self, accession):
        acc = accession.lower()
        try:
            c = http.get_json(f"{CXG}/collections/{acc}")
            return self._coll_rec(c)
        except http.NetError as e:
            if "404" not in str(e) and "400" not in str(e):
                raise
        for d in self.datasets():                      # a dataset id: its collection, with that dataset first
            if d.get("dataset_id") == acc or d.get("dataset_version_id") == acc:
                r = self.get(d["collection_id"])
                r["extra"]["dataset"] = acc
                return r
        raise http.NetError(f"CELLxGENE has no collection or dataset {accession}")

    def files(self, accession):
        acc = accession.lower()
        try:
            c = http.get_json(f"{CXG}/collections/{acc}")
            ds = c.get("datasets") or []
        except http.NetError:
            ds = [d for d in self.datasets() if d.get("dataset_id") == acc or d.get("dataset_version_id") == acc]
        out = []
        for d in ds:
            for a in d.get("assets") or []:
                if (a.get("filetype") or "").upper() == "H5AD":
                    nm = re.sub(r"[^\w.-]+", "_", (d.get("title") or d.get("dataset_id"))[:80]).strip("_")
                    f = file(f"{nm}__{d.get('dataset_id')[:8]}.h5ad", a.get("url"), a.get("filesize"),
                             note=f"{d.get('cell_count') or '?'} cells; {', '.join(_labels(d.get('tissue'))[:3])}")
                    f["dataset_id"] = d.get("dataset_id")
                    out.append(f)
        return out


# ------------------------------------------------------------------ Zenodo
@register
class Zenodo(Connector):
    name, label = "zenodo", "Zenodo"
    assays = ("flow", "qpcr", "plate reader", "western blot", "images", "scrna")
    home = "https://zenodo.org"
    patterns = (r"zenodo\.org/(?:records?|deposit)/(\d+)", r"\b10\.5281/zenodo\.(\d+)")

    def _rec(self, h):
        md = h.get("metadata") or {}
        files = h.get("files") or []
        lic = md.get("license")
        rel = [x.get("identifier") for x in md.get("related_identifiers") or []
               if x.get("relation") in ("isSupplementTo", "isCitedBy", "isDocumentedBy", "references")]
        return record("zenodo", h.get("id"), title=clean(md.get("title")), description=clean(md.get("description"), 1200),
                      date=md.get("publication_date"), doi=h.get("doi"),
                      license=(lic.get("id") if isinstance(lic, dict) else lic),
                      authors=", ".join(c.get("name", "") for c in (md.get("creators") or [])[:6]),
                      url=(h.get("links") or {}).get("self_html") or f"https://zenodo.org/records/{h.get('id')}",
                      n_files=len(files), size=sum(f.get("size") or 0 for f in files) or None,
                      access="open" if (md.get("access_right") or "open") == "open" else "controlled",
                      extra={"related": rel[:6], "type": (md.get("resource_type") or {}).get("type")})

    def search(self, q, n=10):
        d = http.get_json("https://zenodo.org/api/records", {"q": q, "size": n, "sort": "bestmatch"})
        hits = (d.get("hits") or {})
        return {"total": (hits.get("total") if isinstance(hits.get("total"), int) else (hits.get("total") or {}).get("value")),
                "hits": [self._rec(h) for h in hits.get("hits") or []]}

    def get(self, accession):
        return self._rec(http.get_json(f"https://zenodo.org/api/records/{accession}"))

    def files(self, accession):
        h = http.get_json(f"https://zenodo.org/api/records/{accession}")
        out = []
        for f in h.get("files") or []:
            ck = f.get("checksum") or ""
            url = (f.get("links") or {}).get("self") or (f.get("links") or {}).get("content")
            out.append(file(f.get("key") or f.get("filename"), url, f.get("size"),
                            md5=ck.split(":", 1)[1] if ck.startswith("md5:") else None))
        return out


# ------------------------------------------------------------------ Figshare
@register
class Figshare(Connector):
    name, label = "figshare", "Figshare"
    assays = ("flow", "qpcr", "plate reader", "western blot", "images")
    home = "https://figshare.com"
    patterns = (r"figshare\.com/articles/(?:[^/]+/)*(\d{5,})", r"\b10\.6084/m9\.figshare\.(\d+)")

    def search(self, q, n=10):
        d = http.get_json("https://api.figshare.com/v2/articles/search", data={"search_for": q, "page_size": n})
        hits = [record("figshare", h.get("id"), title=clean(h.get("title")), doi=h.get("doi"),
                       date=(h.get("published_date") or "")[:10] or None, url=h.get("url_public_html"))
                for h in d or []]
        return {"total": None, "hits": hits}

    def get(self, accession):
        h = http.get_json(f"https://api.figshare.com/v2/articles/{accession}")
        files = h.get("files") or []
        return record("figshare", h.get("id"), title=clean(h.get("title")), description=clean(h.get("description"), 1200),
                      doi=h.get("doi"), date=(h.get("published_date") or "")[:10] or None,
                      license=(h.get("license") or {}).get("name"), url=h.get("url_public_html"),
                      authors=", ".join(a.get("full_name", "") for a in (h.get("authors") or [])[:6]),
                      n_files=len(files), size=sum(f.get("size") or 0 for f in files) or None,
                      extra={"references": (h.get("references") or [])[:6]})

    def files(self, accession):
        h = http.get_json(f"https://api.figshare.com/v2/articles/{accession}")
        return [file(f.get("name"), f.get("download_url"), f.get("size"), md5=f.get("computed_md5") or None)
                for f in h.get("files") or []]
