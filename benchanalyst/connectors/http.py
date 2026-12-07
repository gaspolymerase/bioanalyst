"""HTTP for the public-database connectors.

What leaves this computer: only the search words and accession numbers the scientist types (or that a paper's text
names), sent as GET requests (Figshare's search is a POST of the query alone) to the public hosts in ALLOWED. No lab
file, file name, sample name or result is ever sent. Downloads come in; nothing goes out. A lab can switch all of it
off: BENCHANALYST_OFFLINE=1, or "Public databases: off" in Settings (config key public_data.enabled).

    get(url, params) -> bytes        get_json(url, params) -> object        get_text(url, params) -> str
    head(url) -> {size, type, url}   download(url, dest, size=, md5=, sha256=, progress=) -> {path, size, md5, sha256}

Small responses are cached under <home>/cache/http for an hour (searches, record metadata), so a page of results opened
twice asks the database once.
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "BenchAnalyst/0.1 (local lab-data analysis; public-data connector)"
# public hosts the connectors may reach (a host matches when it is one of these or ends with "." + one of them)
ALLOWED = (
    "ebi.ac.uk", "europepmc.org",                                    # Europe PMC, BioStudies, ArrayExpress, ENA, PRIDE, SCEA
    "ncbi.nlm.nih.gov", "nlm.nih.gov",                               # PubMed, GEO (E-utilities, HTTPS FTP)
    "crossref.org", "biorxiv.org", "medrxiv.org",
    "cellxgene.cziscience.com",                                      # CELLxGENE Discover (curation API, dataset files)
    "zenodo.org", "figshare.com",
    "openmicroscopy.org",                                            # IDR
    "flowrepository.org", "immport.org",
    "humancellatlas.org",                                            # HCA Data Portal (Azul)
)
# hosts a download may be redirected to (object stores and CDNs behind the databases above)
REDIRECT_OK = ("amazonaws.com", "cloudfront.net", "storage.googleapis.com", "figstatic.com", "r2.cloudflarestorage.com")
TIMEOUT = 40
CACHE_S = 3600
MAX_SMALL = 60 * 1024 * 1024          # a metadata/search response larger than this is refused (use download())
_home = [None]


class NetError(RuntimeError):
    """A request was refused here, failed, or the database answered with an error; the message says which."""


def set_home(home):
    _home[0] = Path(home).expanduser() if home else None


def enabled():
    if os.environ.get("BENCHANALYST_OFFLINE", "").strip() not in ("", "0", "false", "no"):
        return False
    home = _home[0] or Path(os.environ.get("BENCHANALYST_HOME", "~/.benchanalyst")).expanduser()
    try:
        cfg = json.loads((home / "config.json").read_text())
        return (cfg.get("public_data") or {}).get("enabled", True) is not False
    except (OSError, json.JSONDecodeError):
        return True


def _host_ok(url, redirect=False):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    ok = ALLOWED + (REDIRECT_OK if redirect else ())
    return any(host == h or host.endswith("." + h) for h in ok)


def _check(url, redirect=False):
    if not enabled():
        raise NetError("public databases are switched off on this computer (Settings, or BENCHANALYST_OFFLINE)")
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("https", "http") or not _host_ok(url, redirect):
        raise NetError(f"refused: {p.hostname or url} is not one of the public databases BenchAnalyst may reach")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl, redirect=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirects)


def _url(url, params=None):
    if params:
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
        url = f"{url}{'&' if '?' in url else '?'}{q}"
    return url


def _cache_path(key):
    home = _home[0] or Path(os.environ.get("BENCHANALYST_HOME", "~/.benchanalyst")).expanduser()
    return home / "cache" / "http" / (hashlib.sha1(key.encode()).hexdigest() + ".bin")


def get(url, params=None, accept=None, timeout=TIMEOUT, cache_s=CACHE_S, data=None, retries=3):
    """The body of a GET (or of a POST of `data`, a JSON-able query) to a public database."""
    url = _url(url, params)
    _check(url)
    key = url + ("|" + json.dumps(data, sort_keys=True) if data is not None else "")
    cp = _cache_path(key)
    if cache_s and cp.exists() and time.time() - cp.stat().st_mtime < cache_s:
        return cp.read_bytes()
    headers = {"User-Agent": UA, "Accept": accept or "application/json, text/plain, */*"}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
            with _opener.open(req, timeout=timeout) as r:
                n = int(r.headers.get("Content-Length") or 0)
                if n > MAX_SMALL:
                    raise NetError(f"{url} is {n:,} bytes: too large for a metadata request (download it)")
                out = r.read(MAX_SMALL + 1)
                if len(out) > MAX_SMALL:
                    raise NetError(f"{url} is larger than {MAX_SMALL:,} bytes (download it)")
            if cache_s:
                cp.parent.mkdir(parents=True, exist_ok=True)
                cp.write_bytes(out)
            return out
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            msg = ""
            try:
                msg = e.read(400).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                pass
            raise NetError(f"{urllib.parse.urlsplit(url).hostname} answered {e.code} for {url[:160]} {msg[:160]}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
    raise NetError(f"could not reach {urllib.parse.urlsplit(url).hostname}: {last}")


def get_json(url, params=None, **kw):
    raw = get(url, params, accept=kw.pop("accept", "application/json"), **kw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise NetError(f"{url[:160]} did not answer JSON: {raw[:160]!r}") from None


def get_text(url, params=None, **kw):
    return get(url, params, accept=kw.pop("accept", "text/plain, text/html, application/xml, */*"), **kw).decode(
        "utf-8", "replace")


def head(url, timeout=TIMEOUT):
    """Size and type of a file without downloading it (a ranged GET when the server refuses HEAD)."""
    _check(url)
    for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **extra}, method=method)
            with _opener.open(req, timeout=timeout) as r:
                size = r.headers.get("Content-Length")
                cr = r.headers.get("Content-Range")
                if cr and "/" in cr:
                    size = cr.split("/")[-1]
                return {"size": int(size) if size and str(size).isdigit() else None,
                        "type": r.headers.get("Content-Type"), "url": r.geturl()}
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 405, 501):
                continue
            raise NetError(f"{urllib.parse.urlsplit(url).hostname} answered {e.code} for {url[:160]}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise NetError(f"could not reach {urllib.parse.urlsplit(url).hostname}: {e}") from None
    return {"size": None, "type": None, "url": url}


def download(url, dest, size=None, md5=None, sha256=None, progress=None, max_bytes=None, timeout=120, retries=3):
    """Stream a public file to dest (written as dest.part, renamed when complete and checked). Returns its size and
    checksums; a checksum or size that does not match the database's is an error and the file is removed. A dropped
    connection (EBI's FTP-over-HTTPS hosts drop TLS handshakes now and then) is tried again from the start."""
    for attempt in range(retries + 1):
        try:
            return _download(url, dest, size, md5, sha256, progress, max_bytes, timeout)
        except NetError as e:
            if attempt >= retries or "failed:" not in str(e):
                raise
            time.sleep(2 * (attempt + 1))


def _download(url, dest, size, md5, sha256, progress, max_bytes, timeout):
    _check(url)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    h5, h256, n = hashlib.md5(), hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with _opener.open(req, timeout=timeout) as r, open(part, "wb") as f:
            total = size or int(r.headers.get("Content-Length") or 0) or None
            if max_bytes and total and total > max_bytes:
                raise NetError(f"{dest.name} is {total:,} bytes, more than the {max_bytes:,} allowed for this download")
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h5.update(chunk)
                h256.update(chunk)
                n += len(chunk)
                if max_bytes and n > max_bytes:
                    raise NetError(f"{dest.name} passed the {max_bytes:,}-byte limit for this download")
                if progress:
                    progress(n, total)
    except urllib.error.HTTPError as e:
        part.unlink(missing_ok=True)
        raise NetError(f"{urllib.parse.urlsplit(url).hostname} answered {e.code} for {url[:160]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        part.unlink(missing_ok=True)
        raise NetError(f"download of {dest.name} failed: {e}") from None
    except NetError:
        part.unlink(missing_ok=True)
        raise
    got = {"path": str(dest), "size": n, "md5": h5.hexdigest(), "sha256": h256.hexdigest()}
    bad = []
    if size and n != int(size):
        bad.append(f"size {n:,} instead of {int(size):,}")
    if md5 and md5.lower() != got["md5"]:
        bad.append("md5 differs")
    if sha256 and sha256.lower() != got["sha256"]:
        bad.append("sha256 differs")
    if bad:
        part.unlink(missing_ok=True)
        raise NetError(f"{dest.name} did not arrive intact ({'; '.join(bad)}); nothing was kept")
    part.replace(dest)
    return got
