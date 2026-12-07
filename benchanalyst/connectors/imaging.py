"""IDR (Image Data Resource), the Human Cell Atlas Data Portal, ImmPort (metadata) and FlowRepository."""

import json
import re

from . import http
from .base import Connector, clean, file, record, register

IDR = "https://idr.openmicroscopy.org"
AZUL = "https://service.azul.data.humancellatlas.org"


@register
class IDRConnector(Connector):
    name, label = "idr", "IDR (Image Data Resource)"
    assays = ("images",)
    home = IDR
    patterns = (r"\b(idr\d{4})\b",)

    def _studies(self):
        out = []
        for kind in ("projects", "screens"):
            d = http.get_json(f"{IDR}/api/v0/m/{kind}/", {"limit": 500}, cache_s=86400, timeout=90)
            for x in d.get("data") or []:
                out.append({"kind": kind, "id": x.get("@id"), "name": x.get("Name") or "",
                            "description": x.get("Description") or ""})
        return out

    def _rec(self, s):
        m = re.match(r"(idr\d{4})", s["name"])
        return record("idr", m.group(1) if m else f"{s['kind']}:{s['id']}", title=clean(s["name"]),
                      description=clean(s["description"], 1200), assays=["images"],
                      url=f"{IDR}/webclient/?show={'project' if s['kind'] == 'projects' else 'screen'}-{s['id']}",
                      extra={"omero": f"{s['kind']}:{s['id']}",
                             "note": "the original files of the first images are listed from EBI's FTP over HTTPS; "
                                     "a whole study comes by Aspera/Globus (see the study page)"})

    def search(self, q, n=10):
        words = [w for w in re.findall(r"[\w'-]+", q.lower()) if len(w) > 1]
        hits = [self._rec(s) for s in self._studies() if all(w in (s["name"] + " " + s["description"]).lower() for w in words)]
        return {"total": len(hits), "hits": hits[:n]}

    def _find(self, accession):
        for s in self._studies():
            if s["name"].startswith(accession) or f"{s['kind']}:{s['id']}" == accession:
                return s
        raise http.NetError(f"IDR has no study {accession}")

    def get(self, accession):
        return self._rec(self._find(accession))

    def files(self, accession, max_images=24):
        """The original files of up to max_images images of the study (EBI's FTP over HTTPS)."""
        s = self._find(accession)
        if s["kind"] != "projects":
            return []
        out = []
        ds = http.get_json(f"{IDR}/api/v0/m/projects/{s['id']}/datasets/", {"limit": 20}).get("data") or []
        for d in ds:
            imgs = http.get_json(f"{IDR}/api/v0/m/datasets/{d.get('@id')}/images/", {"limit": max_images}).get("data") or []
            for im in imgs:
                # the original file, served by EBI over HTTPS (the web app's own download asks for a login)
                try:
                    paths = http.get_json(f"{IDR}/webgateway/original_file_paths/{im.get('@id')}/").get("client") or []
                except http.NetError:
                    paths = []
                for pth in paths[:1]:
                    rel = re.sub(r"^uod/idr/incoming/", "", pth)
                    out.append(file(rel.rsplit("/", 1)[-1], f"https://ftp.ebi.ac.uk/pub/databases/IDR/{rel}", None,
                                    note=f"original file of image {im.get('@id')} ({d.get('Name', '')})", exact=False))
                if len(out) >= max_images:
                    return out
        return out


@register
class HCA(Connector):
    name, label = "hca", "Human Cell Atlas Data Portal"
    assays = ("scrna",)
    slow = True
    home = "https://data.humancellatlas.org"
    patterns = (r"data\.humancellatlas\.org/explore/projects/([0-9a-f-]{36})",)

    def _catalog(self):
        return http.get_json(f"{AZUL}/index/catalogs", cache_s=86400).get("default_catalog")

    def _projects(self):
        cat, out, url = self._catalog(), [], f"{AZUL}/index/projects"
        params = {"catalog": cat, "size": 50}             # Azul's limit
        for _ in range(16):
            d = http.get_json(url, params, cache_s=86400, timeout=90)
            out += d.get("hits") or []
            nxt = (d.get("pagination") or {}).get("next")
            if not nxt:
                break
            url, params = nxt, None
        return out

    def _rec(self, h):
        p = (h.get("projects") or [{}])[0]
        pubs = p.get("publications") or []
        return record("hca", h.get("entryId"), title=clean(p.get("projectTitle")),
                      description=clean(p.get("projectDescription"), 1200),
                      doi=(pubs[0].get("doi") if pubs else None),
                      organism=", ".join(o for o in ((h.get("donorOrganisms") or [{}])[0].get("genusSpecies") or [])[:2]) or None,
                      url=f"https://data.humancellatlas.org/explore/projects/{h.get('entryId')}", assays=["scrna"],
                      extra={"cells": ((h.get("cellSuspensions") or [{}])[0].get("totalCells"))})

    def search(self, q, n=10):
        words = [w for w in re.findall(r"[\w'-]+", q.lower()) if len(w) > 1]
        hits = []
        for h in self._projects():
            p = (h.get("projects") or [{}])[0]
            text = f"{p.get('projectTitle', '')} {p.get('projectDescription', '')}".lower()
            if all(w in text for w in words):
                hits.append(self._rec(h))
        return {"total": len(hits), "hits": hits[:n]}

    def get(self, accession):
        d = http.get_json(f"{AZUL}/index/projects/{accession}", {"catalog": self._catalog()})
        return self._rec(d)

    def files(self, accession):
        cat = self._catalog()
        d = http.get_json(f"{AZUL}/index/files", {"catalog": cat, "size": 200,
                                                  "filters": json.dumps({"projectId": {"is": [accession]}})})
        out = []
        for h in d.get("hits") or []:
            for f in h.get("files") or []:
                if (f.get("format") or "").lower() in ("fastq.gz", "fastq", "bam"):
                    continue
                url = f.get("url") or (f"{AZUL}/repository/files/{f.get('uuid')}?catalog={cat}"
                                       + (f"&version={f.get('version')}" if f.get("version") else ""))
                out.append(file(f.get("name"), url, f.get("size"), sha256=f.get("sha256"),
                                note=f.get("contentDescription") and ", ".join(f.get("contentDescription"))))
        return out


@register
class ImmPort(Connector):
    name, label = "immport", "ImmPort (metadata; downloads need an ImmPort login)"
    assays = ("flow", "ELISA", "clinical")
    home = "https://www.immport.org"
    patterns = (r"\b(SDY\d{2,5})\b",)

    def _rec(self, s, sid):
        pm = s.get("pubmed_id") or []
        return record("immport", sid, title=clean(s.get("brief_title") or s.get("official_title")),
                      doi=s.get("doi"), pmid=str(pm[0]) if isinstance(pm, list) and pm else (str(pm) if pm else None),
                      description=clean(s.get("brief_description") or s.get("description"), 1200),
                      date=s.get("actual_start_date") or s.get("initial_data_release_date"), access="login",
                      url=f"https://www.immport.org/shared/study/{sid}",
                      assays=[a.lower() for a in (s.get("assay_method_count") or {})][:6] if isinstance(s.get("assay_method_count"), dict) else [],
                      extra={"note": "ImmPort files are downloaded with an ImmPort account (Aspera); BenchAnalyst shows "
                                     "the study and links to it"})

    def search(self, q, n=10):
        d = http.get_json("https://www.immport.org/data/query/api/search/study", {"term": q, "pageSize": n})
        hits = (d.get("hits") or {})
        return {"total": (hits.get("total") or {}).get("value"),
                "hits": [self._rec(h.get("_source") or {}, h.get("_id")) for h in (hits.get("hits") or [])[:n]]}

    def get(self, accession):
        d = http.get_json("https://www.immport.org/data/query/api/search/study", {"term": accession, "pageSize": 3})
        for h in (d.get("hits") or {}).get("hits") or []:
            if h.get("_id") == accession:
                return self._rec(h.get("_source") or {}, accession)
        raise http.NetError(f"ImmPort has no study {accession}")


@register
class FlowRepository(Connector):
    name, label = "flowrepository", "FlowRepository"
    assays = ("flow",)
    home = "https://flowrepository.org"
    patterns = (r"\b(FR-FCM-[A-Z0-9]{4})\b",)
    can_search = False          # its API needs a key and the site did not answer when this was built (2026-12-03)

    def search(self, q, n=10):
        return {"total": 0, "hits": []}

    def get(self, accession):
        try:
            http.get_text(f"https://flowrepository.org/id/{accession}", timeout=20, retries=0)
        except http.NetError as e:
            why = ("its HTTPS certificate is not valid (expired when checked on 2026-12-03), so BenchAnalyst does not "
                   "connect to it" if "CERTIFICATE" in str(e).upper() else f"it did not answer ({e})")
            raise http.NetError(f"FlowRepository: {why}. Many FlowRepository sets are also on Zenodo or Figshare: search "
                                "there for the accession or the paper.") from None
        return record("flowrepository", accession, title=f"FlowRepository {accession}", assays=["flow"],
                      url=f"https://flowrepository.org/id/{accession}", access="login",
                      extra={"note": "download the FCS files from the FlowRepository page"})
