"""Papers: Europe PMC (search, open-access full text with its sections, text-mined accessions), PubMed, Crossref,
bioRxiv. Full text is read only from Europe PMC's open-access corpus; nothing is scraped from publisher sites."""

import re
import xml.etree.ElementTree as ET

from . import http
from .base import Connector, clean, record, register

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
EPMC_ANN = "https://www.ebi.ac.uk/europepmc/annotations_api/annotationsByArticleIds"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
DOI_RE = r"\b(10\.\d{4,9}/[^\s\"<>]+[^\s\"<>.,;)\]])"


def _epmc_record(h):
    ji = (h.get("journalInfo") or {}).get("journal") or {}
    return record("europepmc", h.get("pmcid") or h.get("pmid") or h.get("id"), kind="paper",
                  title=clean(h.get("title")), description=clean(h.get("abstractText"), 1200),
                  date=h.get("firstPublicationDate") or h.get("pubYear"), doi=h.get("doi"), pmid=h.get("pmid"),
                  pmcid=h.get("pmcid"), journal=ji.get("title") or h.get("journalTitle"),
                  authors=h.get("authorString"),
                  url=(f"https://europepmc.org/article/PMC/{h['pmcid']}" if h.get("pmcid") else
                       f"https://europepmc.org/article/MED/{h['pmid']}" if h.get("pmid") else None),
                  extra={"open_access": h.get("isOpenAccess") == "Y", "cited_by": h.get("citedByCount"),
                         "source": h.get("source"), "in_epmc": h.get("inEPMC") == "Y"})


@register
class EuropePMC(Connector):
    name, label, kinds = "europepmc", "Europe PMC", ("paper",)
    home = "https://europepmc.org"
    patterns = (r"\b(PMC\d{5,9})\b",)

    def search(self, q, n=10):
        d = http.get_json(f"{EPMC}/search", {"query": q, "format": "json", "pageSize": n, "resultType": "core"})
        hits = (d.get("resultList") or {}).get("result") or []
        return {"total": d.get("hitCount"), "hits": [_epmc_record(h) for h in hits]}

    def find(self, identifier):
        """One paper from a DOI, PMID, PMCID or a URL that contains one."""
        s = str(identifier).strip()
        m = re.search(DOI_RE, s)
        if m:
            q = f'DOI:"{m.group(1)}"'
        elif re.search(r"\bPMC\d+\b", s, re.I):
            q = f"PMCID:{re.search(r'PMC\d+', s, re.I).group(0).upper()}"
        elif re.fullmatch(r"\d{5,9}", s):
            q = f"EXT_ID:{s} AND SRC:MED"
        else:
            q = s
        hits = self.search(q, 3)["hits"]
        if not hits:
            raise http.NetError(f"Europe PMC has no paper for {s!r}")
        return hits[0]

    def get(self, accession):
        return self.find(accession)

    def full_text(self, pmcid):
        """The open-access full text as {title, sections: [{title, text, kind}], data_availability, tables, source};
        None when neither PMC (NCBI) nor Europe PMC sends more than the abstract (not open access, or both failing).
        NCBI's PMC answers first: Europe PMC's full-text service sometimes answers 500 after 40 s."""
        num = re.sub(r"\D", "", str(pmcid))
        tries = (("PMC (NCBI)", f"{EUTILS}/efetch.fcgi", {"db": "pmc", "id": num, "tool": "benchanalyst"}),
                 ("Europe PMC", f"{EPMC}/PMC{num}/fullTextXML", None))
        self.last_full_text_errors = []
        for source, url, params in tries:
            try:
                xml = http.get(url, params, accept="application/xml", cache_s=86400 * 7, timeout=45, retries=1)
                ft = parse_jats(xml)
            except (http.NetError, ET.ParseError) as e:
                self.last_full_text_errors.append(f"{source}: {str(e)[:160]}")
                continue
            if any(s["kind"] not in ("abstract",) for s in ft["sections"]):
                ft["source"] = source
                return ft
            self.last_full_text_errors.append(f"{source}: abstract only")
        return None

    def accessions(self, pmcid):
        """Accession numbers Europe PMC's text mining found in the paper: [{accession, db, section}]."""
        try:
            d = http.get_json(EPMC_ANN, {"articleIds": f"PMC:{pmcid}", "type": "Accession Numbers", "format": "JSON"})
        except http.NetError:
            return []
        from . import resolve           # only accessions a connector knows (the annotations also list proteins,
        out, seen = [], set()           # antibodies and cited DOIs)
        for art in d or []:
            for a in art.get("annotations") or []:
                sec = (a.get("section") or "").split(" (")[0]
                if sec.lower().startswith("reference"):
                    continue
                for db, acc in resolve(a.get("exact") or ""):
                    if db not in ("crossref", "europepmc", "pubmed", "biorxiv") and (db, acc) not in seen:
                        seen.add((db, acc))
                        out.append({"accession": acc, "db": db, "section": sec})
        return out


SECTION_KINDS = (
    ("methods", r"method|materials|experimental (procedures|design|model)|star\W*methods|online methods|procedures"),
    ("data", r"data (and code )?availab|accession|deposit|code availab|availability of data|data sharing|resources? availab"),
    ("results", r"^results|result and discussion"),
    ("abstract", r"^abstract|^summary"),
    ("intro", r"introduction|background"),
    ("discussion", r"discussion|conclusion"),
)


def _text(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _kind(title):
    t = (title or "").lower().strip()
    for k, pat in SECTION_KINDS:
        if re.search(pat, t):
            return k
    return "other"


def parse_jats(xml_bytes):
    """Sections of a JATS full text: each top-level and nested <sec> with its title and paragraphs, its kind (methods,
    data, results, ...) inherited from the nearest titled ancestor; the data-availability notes; table captions."""
    root = ET.fromstring(xml_bytes)
    title = _text(root.find(".//article-title")) if root.find(".//article-title") is not None else None
    sections = []

    def walk(sec, parent_kind, path):
        t = sec.find("title")
        st = _text(t) if t is not None else ""
        kind = _kind(st)
        st_type = (sec.get("sec-type") or "").lower()
        if kind == "other" and st_type:
            kind = _kind(st_type.replace("-", " "))
        if kind == "other":
            kind = parent_kind
        paras = [_text(p) for p in sec if p.tag in ("p", "list", "disp-quote", "statement")]
        if paras:
            sections.append({"title": " / ".join([*path, st] if st else path) or st, "kind": kind,
                             "text": "\n\n".join(x for x in paras if x)})
        for sub in sec.findall("sec"):
            walk(sub, kind, [*path, st] if st else path)

    abstract = root.find(".//abstract")
    if abstract is not None:
        sections.append({"title": "Abstract", "kind": "abstract", "text": _text(abstract)})
    body = root.find(".//body")
    if body is not None:
        for sec in body.findall("sec"):
            walk(sec, "other", [])
        loose = [_text(p) for p in body.findall("p")]
        if loose:
            sections.insert(1, {"title": "Main text", "kind": "results", "text": "\n\n".join(loose)})
    back = root.find(".//back")
    if back is not None:
        for sec in back.iter("sec"):
            t = sec.find("title")
            st = _text(t) if t is not None else (sec.get("sec-type") or "")
            paras = [_text(p) for p in sec.findall("p")]
            if paras and not any(s["title"] == st for s in sections):
                k = _kind(st) if _kind(st) != "other" else _kind((sec.get("sec-type") or "").replace("-", " "))
                sections.append({"title": st, "kind": k, "text": "\n\n".join(paras)})
        for n in back.iter("notes"):
            if "data" in (n.get("notes-type") or "").lower() or "availab" in _text(n)[:80].lower():
                sections.append({"title": "Data availability", "kind": "data", "text": _text(n)})
    tables = [{"label": _text(t.find("label")) if t.find("label") is not None else "",
               "caption": _text(t.find("caption")) if t.find("caption") is not None else ""}
              for t in root.iter("table-wrap")]
    return {"title": title, "sections": sections, "tables": tables,
            "data_availability": "\n\n".join(s["text"] for s in sections if s["kind"] == "data")}


@register
class PubMed(Connector):
    name, label, kinds = "pubmed", "PubMed", ("paper",)
    home = "https://pubmed.ncbi.nlm.nih.gov"
    patterns = (r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{5,9})", r"\bPMID:?\s*(\d{5,9})\b")

    def search(self, q, n=10):
        d = http.get_json(f"{EUTILS}/esearch.fcgi", {"db": "pubmed", "term": q, "retmode": "json", "retmax": n,
                                                    "tool": "benchanalyst"})
        ids = (d.get("esearchresult") or {}).get("idlist") or []
        total = int((d.get("esearchresult") or {}).get("count") or 0)
        return {"total": total, "hits": self._summaries(ids)}

    def _summaries(self, ids):
        if not ids:
            return []
        d = http.get_json(f"{EUTILS}/esummary.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "json",
                                                     "tool": "benchanalyst"})
        res = d.get("result") or {}
        out = []
        for i in ids:
            s = res.get(i) or {}
            aid = {a.get("idtype"): a.get("value") for a in s.get("articleids") or []}
            out.append(record("pubmed", i, kind="paper", title=clean(s.get("title")), date=s.get("pubdate"),
                              journal=s.get("fulljournalname"), doi=aid.get("doi"), pmid=i,
                              pmcid=aid.get("pmc"), authors=", ".join(a.get("name", "") for a in (s.get("authors") or [])[:6]),
                              url=f"https://pubmed.ncbi.nlm.nih.gov/{i}/"))
        return out

    def get(self, accession):
        r = self._summaries([str(accession)])
        if not r or not r[0]["title"]:
            raise http.NetError(f"PubMed has no record {accession}")
        return r[0]


@register
class Crossref(Connector):
    name, label, kinds = "crossref", "Crossref", ("paper",)
    home = "https://www.crossref.org"
    patterns = (DOI_RE,)

    def search(self, q, n=10):
        d = http.get_json("https://api.crossref.org/works", {"query": q, "rows": n})
        items = (d.get("message") or {}).get("items") or []
        return {"total": (d.get("message") or {}).get("total-results"), "hits": [self._rec(x) for x in items]}

    def _rec(self, m):
        dp = (m.get("published") or m.get("published-print") or m.get("published-online") or m.get("created") or {})
        parts = (dp.get("date-parts") or [[None]])[0]
        lic = (m.get("license") or [{}])[0].get("URL")
        return record("crossref", m.get("DOI"), kind="paper", title=clean((m.get("title") or [""])[0]),
                      journal=(m.get("container-title") or [None])[0], doi=m.get("DOI"),
                      date="-".join(str(p) for p in parts if p), license=lic, url=m.get("URL"),
                      authors=", ".join(f"{a.get('given', '')} {a.get('family', '')}".strip()
                                        for a in (m.get("author") or [])[:6]))

    def get(self, accession):
        d = http.get_json(f"https://api.crossref.org/works/{accession}")
        return self._rec(d.get("message") or {})


@register
class BioRxiv(Connector):
    name, label, kinds = "biorxiv", "bioRxiv / medRxiv", ("paper",)
    home = "https://www.biorxiv.org"
    patterns = (r"\b(10\.1101/\d{4}\.\d{2}\.\d{2}\.\d+)",)
    can_search = False             # the public API looks up DOIs and date ranges, it has no text search

    def search(self, q, n=10):
        return {"total": 0, "hits": []}

    def get(self, accession):
        for server in ("biorxiv", "medrxiv"):
            d = http.get_json(f"https://api.biorxiv.org/details/{server}/{accession}")
            col = d.get("collection") or []
            if col:
                c = col[-1]
                return record("biorxiv", c.get("doi"), kind="paper", title=clean(c.get("title")),
                              description=clean(c.get("abstract"), 1200), date=c.get("date"), doi=c.get("doi"),
                              authors=c.get("authors"), journal=server, license=c.get("license"),
                              url=f"https://www.{server}.org/content/{c.get('doi')}v{c.get('version')}",
                              extra={"published_doi": None if c.get("published") in (None, "NA") else c.get("published"),
                                     "category": c.get("category"), "jats": c.get("jatsxml")})
        raise http.NetError(f"bioRxiv/medRxiv have no preprint {accession}")
