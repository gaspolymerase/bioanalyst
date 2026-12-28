"""PubMed Central Open Access articles and their supplementary files from the public AWS bucket `pmc-oa-opendata`.

The bucket (https://registry.opendata.aws/ncbi-pmc, NIH NLM; no credentials) holds every open-access article as
`PMC<id>.<version>/`: the article (pdf, txt, xml), figures and supplementary files (source data, raw images,
spreadsheets), plus `PMC<id>.<version>.json` with the DOI, citation, licence and every file's md5. It is reachable
from sandboxes where Zenodo, figshare, GEO and the NCBI web APIs are not, which is how the plate-reader and gel tasks
of eval/RECENT-PAPERS-EVAL.md were found. The bucket has no DOI index: give the PMCID (printed on the article's PMC
page and in most publishers' "PMC" links).

    .venv/bin/python eval/pmc_oa.py info PMC12321125                 # metadata: DOI, title, licence, files
    .venv/bin/python eval/pmc_oa.py ls PMC12321125 [--match '\\.s0\\d\\d\\.']   # files, with sizes
    .venv/bin/python eval/pmc_oa.py get PMC12321125 OUT_DIR [--match 'xlsx$'] [--include-article]

`get` downloads into OUT_DIR/<PMCID>.<version>/ (a new folder: treat the files as untrusted data), checks each file's
md5 against the metadata, skips files already there with the right md5, and writes `source.json` (DOI, licence,
URLs, md5s, date) for the task's provenance. Only CC BY / CC0 / CC BY-SA articles are fetched unless
--any-license is given (the evaluation tasks keep data that may be redistributed).
"""

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
OPEN_LICENSES = {"CC BY", "CC0", "CC BY-SA", "CC BY 4.0", "CC0 1.0"}
ARTICLE_EXT = (".pdf", ".txt", ".xml", ".json")


def _get(url, timeout=60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def _list(prefix, delimiter=None):
    """(keys with sizes, common prefixes) under prefix, all pages."""
    keys, prefixes, token = [], [], None
    while True:
        q = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if delimiter:
            q["delimiter"] = delimiter
        if token:
            q["continuation-token"] = token
        xml = _get(f"{BUCKET}/?{urllib.parse.urlencode(q)}").decode()
        keys += [(k, int(s)) for k, s in re.findall(r"<Key>([^<]+)</Key>.*?<Size>(\d+)</Size>", xml, re.S)]
        prefixes += re.findall(r"<Prefix>([^<]+)</Prefix>", xml)[1:] if delimiter else []
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", xml)
        if not m:
            return keys, prefixes
        token = m.group(1)


def resolve(pmcid):
    """'PMC12321125' or 'PMC12321125.1' -> the latest (or given) version's folder name."""
    pmcid = pmcid.strip().upper()
    if not pmcid.startswith("PMC"):
        pmcid = "PMC" + pmcid
    if re.fullmatch(r"PMC\d+\.\d+", pmcid):
        return pmcid
    if not re.fullmatch(r"PMC\d+", pmcid):
        raise SystemExit(f"not a PMCID: {pmcid!r}")
    _, prefixes = _list(pmcid + ".", delimiter="/")
    versions = sorted((p.rstrip("/") for p in prefixes if re.fullmatch(pmcid + r"\.\d+/", p)),
                      key=lambda v: int(v.rsplit(".", 1)[1]))
    if not versions:
        raise SystemExit(f"{pmcid} is not in the open-access bucket (not open access, or not yet released)")
    return versions[-1]


def info(pmcid):
    folder = resolve(pmcid)
    meta = json.loads(_get(f"{BUCKET}/{folder}/{folder}.json"))
    meta["folder"] = folder
    return meta


def files(meta):
    """[(name, url, md5)] of every file the metadata lists (article and media)."""
    out = []
    urls = [meta.get(k) for k in ("pdf_url", "text_url", "xml_url")] + list(meta.get("media_urls") or [])
    for u in urls:
        if not u:
            continue
        path, _, q = u.removeprefix("s3://pmc-oa-opendata/").partition("?")
        md5 = urllib.parse.parse_qs(q).get("md5", [None])[0]
        out.append((path.rsplit("/", 1)[-1], f"{BUCKET}/{urllib.parse.quote(path)}", md5))
    return out


def _md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get(pmcid, out_dir, match=None, include_article=False, any_license=False):
    meta = info(pmcid)
    lic = str(meta.get("license_code") or "")
    if not any_license and lic not in OPEN_LICENSES:
        raise SystemExit(f"{meta['folder']} is licensed {lic!r}, not CC BY / CC0 / CC BY-SA; use --any-license only "
                         "for data that will not be redistributed")
    dest = Path(out_dir) / meta["folder"]
    dest.mkdir(parents=True, exist_ok=True)
    rx = re.compile(match) if match else None
    got = []
    for name, url, md5 in files(meta):
        if name.endswith(ARTICLE_EXT) and name.startswith(meta["folder"]) and not include_article:
            continue
        if rx and not rx.search(name):
            continue
        p = dest / name
        if not (p.exists() and md5 and _md5(p) == md5):
            p.write_bytes(_get(url, timeout=600))
        ok = md5 is None or _md5(p) == md5
        if not ok:
            raise SystemExit(f"md5 mismatch for {name}: the download is incomplete or the bucket changed")
        got.append({"file": name, "url": url, "md5": md5, "bytes": p.stat().st_size})
    (dest / "source.json").write_text(json.dumps(
        {"pmcid": meta.get("pmcid"), "version": meta.get("version"), "doi": meta.get("doi"),
         "title": meta.get("title"), "citation": meta.get("citation"), "license": lic,
         "retracted": meta.get("is_retracted"), "source": "PMC Open Access, s3://pmc-oa-opendata (NIH NLM)",
         "fetched": dt.date.today().isoformat(), "files": got}, indent=1))
    return dest, got, meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("info", "ls", "get"):
        s = sub.add_parser(c)
        s.add_argument("pmcid")
        if c == "get":
            s.add_argument("out_dir")
            s.add_argument("--include-article", action="store_true")
            s.add_argument("--any-license", action="store_true")
        if c in ("ls", "get"):
            s.add_argument("--match", help="regular expression on file names")
    a = ap.parse_args(argv)
    if a.cmd == "info":
        m = info(a.pmcid)
        print(json.dumps({k: m.get(k) for k in ("folder", "pmcid", "doi", "title", "citation", "license_code",
                                               "is_retracted", "is_manuscript")}, indent=1))
    elif a.cmd == "ls":
        folder = resolve(a.pmcid)
        rx = re.compile(a.match) if a.match else None
        keys, _ = _list(folder + "/")
        for k, size in keys:
            name = k.rsplit("/", 1)[-1]
            if not rx or rx.search(name):
                print(f"{size:>12,d}  {name}")
    else:
        dest, got, meta = get(a.pmcid, a.out_dir, a.match, a.include_article, a.any_license)
        if meta.get("is_retracted"):
            print("WARNING: the article is marked retracted", file=sys.stderr)
        print(f"{len(got)} file(s) in {dest} (md5 checked); provenance in {dest / 'source.json'}")


if __name__ == "__main__":
    main()
