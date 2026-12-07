"""What every connector returns, and the registry.

A connector is one public database. It can search (papers or datasets), describe one record, list a record's files
and say which BenchAnalyst analysis they fit. Records and files are plain dicts:

    record: {db, accession, kind ("paper" | "dataset"), title, description, date, organism, url, doi, pmid, pmcid,
             journal, authors, license, access ("open" | "controlled" | "login"), assays [...], n_files, size, extra}
    file:   {name, size, url, md5, sha256, assay, note}

`access` other than "open" means BenchAnalyst cannot fetch the files itself (EGA, dbGaP, ImmPort downloads): the record
says where to request them.
"""

import re

REGISTRY: dict = {}

# file name -> the analysis it fits (as library.DATA_SUFFIXES, plus the archives databases use)
SUFFIX_ASSAY = {
    ".fcs": "flow", ".lmd": "flow",
    ".h5ad": "scrna", ".loom": "scrna", ".mtx": "scrna", ".mtx.gz": "scrna", ".h5": "scrna", ".rds": "scrna",
    "barcodes.tsv.gz": "scrna", "features.tsv.gz": "scrna", "genes.tsv.gz": "scrna", "matrix.mtx.gz": "scrna",
    ".tif": "images", ".tiff": "images", ".ome.tif": "images", ".ome.tiff": "images", ".png": "images",
    ".jpg": "images", ".czi": "images", ".nd2": "images", ".lif": "images", ".svs": "images",
    ".xlsx": "table", ".xls": "table", ".csv": "table", ".tsv": "table", ".txt": "table",
    ".eds": "qpcr", ".rdml": "qpcr", ".pcrd": "qpcr",
    ".raw": "proteomics", ".mzml": "proteomics", ".mzid": "proteomics",
    ".fastq.gz": "reads", ".fq.gz": "reads", ".bam": "reads", ".cram": "reads",
    ".tar": "archive", ".tar.gz": "archive", ".tgz": "archive", ".zip": "archive",
}


def assay_of(name):
    n = str(name).lower()
    for suf in sorted(SUFFIX_ASSAY, key=len, reverse=True):
        if n.endswith(suf):
            return SUFFIX_ASSAY[suf]
    if n.endswith(".gz"):
        return assay_of(n[:-3])
    return None


def record(db, accession, **kw):
    r = {"db": db, "accession": str(accession), "kind": "dataset", "title": None, "description": None, "date": None,
         "organism": None, "url": None, "doi": None, "pmid": None, "pmcid": None, "journal": None, "authors": None,
         "license": None, "access": "open", "assays": [], "n_files": None, "size": None, "extra": {}}
    r.update({k: v for k, v in kw.items() if v is not None})
    return r


def file(name, url, size=None, md5=None, sha256=None, note=None, exact=True):
    """exact=False: the size is the database's rounded or approximate figure (not checked after the download)."""
    return {"name": name, "url": url, "size": int(size) if size not in (None, "") else None, "md5": md5,
            "sha256": sha256, "assay": assay_of(name), "note": note, "exact_size": bool(exact)}


def clean(text, n=None):
    t = re.sub(r"<[^>]+>", " ", str(text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return (t[:n] + "…") if n and len(t) > n else t


UNITS = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}


def listing(page):
    """(name, approximate bytes) of every file in an Apache/nginx folder listing, plain-text or table format."""
    import html as _html
    out = []
    for m in re.finditer(r'<a href="([^"?/#][^"]*)">[^<]*</a>', page):
        name = m.group(1)
        if name.startswith(("http", "/", "..")) or name.endswith("/"):
            continue
        tail = re.sub(r"<[^>]+>", " ", page[m.end():m.end() + 300])
        s = re.search(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d)?\s+([\d.]+)\s*([KMGT]?)B?\b", tail)
        size = int(float(s.group(1)) * UNITS[s.group(2).upper()]) if s else None
        out.append((_html.unescape(name), size))
    return out


class Connector:
    name = ""            # short id used in URLs and the CLI
    label = ""           # as people call it
    kinds = ("dataset",)
    assays = ()          # what its data usually are (for the search filter)
    home = ""            # landing page
    patterns = ()        # regexes of its accessions (group 1 = the accession)
    can_search = True
    slow = False         # its search lists the whole index the first time (cached a day): not in the default search

    def search(self, q, n=10):
        raise NotImplementedError

    def get(self, accession):
        raise NotImplementedError

    def files(self, accession):
        return []

    def match(self, text):
        for p in self.patterns:
            m = re.search(p, text, re.I)
            if m:
                return m.group(1)
        return None


def register(cls):
    REGISTRY[cls.name] = cls()
    return cls
