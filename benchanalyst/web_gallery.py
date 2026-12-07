"""Workflow packages and the community gallery (workflow_pkg.py), registered from web.py's create_app in a few lines.

    POST /api/workflows/{slug}/export/preview   {author, license, sheet, figure_page} -> what the package would share and
                                                what is removed (nothing is written)
    POST /api/workflows/{slug}/export           the same body -> the .bawf file (an attachment); the placeholder ->
                                                sample-name mapping stays in <home>/workflows/.exports/
    POST /api/workflows/{slug}/publish          the same body -> {filename, sha256, data (base64), index_entry, steps}: the
                                                package and how to submit it to the community repository; nothing is
                                                uploaded or pushed
    POST /api/packages/preview?name=<file>      the .bawf file as the request body -> the import preview, with a token
    GET  /api/packages/{token}                  that preview again (the page was reloaded)
    POST /api/packages/{token}/import           {name?} -> the new workflow, flagged for review; nothing runs
    GET  /api/gallery                           the sources, the packages of local folders (read now) and the entries of
                                                index URLs fetched earlier (no URL is fetched here)
    POST /api/gallery/fetch                     {source}: fetch that index URL now (timeout, size limit; a malformed index
                                                is refused)
    POST /api/gallery/preview                   {source, entry}: that entry's package (read, or fetched now, and checked
                                                against the index's sha256) -> the import preview, with a token
    GET  /api/gallery/sources                   the lab's gallery sources and community repository (<home>/gallery.json)
    PUT  /api/gallery/sources                   {sources: [{location, label?}], community_repo?}

A source is a folder on this computer or a share (its index.json, else its *.bawf files) or the URL of an index: a JSON
list of {name, description, assays, author, url, sha256, validation} (license optional), e.g. raw files in a public
GitHub repository. URLs are fetched only when the scientist asks (Fetch, Preview), by the server, over http(s) only,
with a time limit and a size limit.
"""

import base64
import hashlib
import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from . import __version__
from . import workflow_pkg as pkg
from . import workflows as wf_mod

INDEX_MAX = 1 * 2 ** 20                 # an index file
INDEX_TIMEOUT_S = 10.0
PACKAGE_TIMEOUT_S = 20.0
MAX_ENTRIES = 500
MAX_SOURCES = 20
STAGE_KEEP_S = 24 * 3600
TOKEN = re.compile(r"^[a-f0-9]{32}$")
HEX64 = re.compile(r"^[a-fA-F0-9]{64}$")


class ExportBody(BaseModel):
    author: str | None = None
    license: str = pkg.DEFAULT_LICENSE
    sheet: bool = True
    figure_page: bool = True


class ImportBody(BaseModel):
    name: str | None = None


class FetchBody(BaseModel):
    source: str


class EntryBody(BaseModel):
    source: str
    entry: str


class SourcesBody(BaseModel):
    sources: list = []
    community_repo: str | None = None


class IndexRefused(ValueError):
    pass


class FetchError(ValueError):
    pass


# ------------------------------------------------------------------ fetching a URL (on the scientist's action only)
class _HttpOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme not in ("http", "https"):
            raise FetchError(f"the server redirected to a non-web address ({newurl[:80]})")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, *, limit, timeout):
    """The bytes at an http(s) URL, at most `limit` of them, within `timeout` seconds in all. Raises FetchError."""
    p = urllib.parse.urlparse(str(url))
    if p.scheme not in ("http", "https") or not p.netloc:
        raise FetchError("only http:// and https:// addresses can be fetched")
    opener = urllib.request.build_opener(_HttpOnly)
    req = urllib.request.Request(url, headers={"User-Agent": f"BenchAnalyst/{__version__}",
                                               "Accept": "application/json, application/zip, */*"})
    t0 = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as r:
            n = r.headers.get("Content-Length")
            if n and n.isdigit() and int(n) > limit:
                raise FetchError(f"it is {int(n) // 1024} KB; at most {limit // 1024} KB")
            buf = bytearray()
            read = getattr(r, "read1", r.read)      # what has arrived (a slow server is checked against the deadline)
            while True:
                if time.monotonic() - t0 > timeout:
                    raise FetchError(f"it did not arrive within {timeout:g} s")
                chunk = read(min(65536, limit + 1 - len(buf)))
                if not chunk:
                    break
                buf += chunk
                if len(buf) > limit:
                    raise FetchError(f"it is larger than {limit // 1024} KB")
            return bytes(buf)
    except FetchError:
        raise
    except urllib.error.HTTPError as e:
        raise FetchError(f"the server answered HTTP {e.code}") from None
    except (TimeoutError, OSError) as e:      # socket.timeout is a TimeoutError; URLError is an OSError
        reason = getattr(e, "reason", e)
        if isinstance(reason, TimeoutError) or "timed out" in str(reason):
            raise FetchError(f"the server did not answer within {timeout:g} s") from None
        raise FetchError(f"it could not be reached ({str(reason)[:120]})") from None


# ------------------------------------------------------------------ an index
def parse_index(raw):
    """A gallery index checked: [{name, description, assays, author, license, url, sha256, validation}]. A malformed
    index is refused as a whole (IndexRefused, saying which entry and what is wrong)."""
    try:
        x = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise IndexRefused("the index is not valid JSON") from None
    if not isinstance(x, list):
        raise IndexRefused("the index is not a JSON list of packages")
    if len(x) > MAX_ENTRIES:
        raise IndexRefused(f"the index lists {len(x)} packages; at most {MAX_ENTRIES}")
    out = []
    for k, e in enumerate(x, 1):
        if not isinstance(e, dict):
            raise IndexRefused(f"entry {k} is not an object")

        def text(key, lim, required=False, entry=e, k=k):
            v = entry.get(key)
            if v is None or v == "":
                if required:
                    raise IndexRefused(f"entry {k} has no {key}")
                return None
            if not isinstance(v, str) or len(v) > lim:
                raise IndexRefused(f"entry {k}: {key} is not text of at most {lim} characters")
            v, _ = pkg.clean_text(v)
            return v.strip()
        row = {"name": text("name", 120, True), "description": text("description", 1000) or "",
               "author": text("author", 200), "license": text("license", 60), "url": text("url", 2000, True)}
        sha = e.get("sha256")
        if not isinstance(sha, str) or not HEX64.match(sha):
            raise IndexRefused(f"entry {k} ({row['name'][:40]}): sha256 is not 64 hex characters")
        row["sha256"] = sha.lower()
        assays = e.get("assays") or []
        if not isinstance(assays, list) or len(assays) > 10 or not all(isinstance(a, str) and len(a) < 40
                                                                       for a in assays):
            raise IndexRefused(f"entry {k}: assays is not a short list of names")
        row["assays"] = assays
        val = e.get("validation")
        if isinstance(val, str) and val.strip().lower() in ("", "not validated", "none"):
            val = []
        try:
            row["validation"] = pkg.clean_validation(val or [])
        except ValueError as err:
            raise IndexRefused(f"entry {k}: {err}") from None
        out.append(row)
    return out


def _source_id(location):
    return hashlib.sha1(str(location).encode()).hexdigest()[:10]


def _is_url(s):
    return bool(re.match(r"^https?://", str(s or ""), re.I))


def register(app, *, home, workflows, shared_workflow_dirs):
    home = Path(home)
    cfg_path = home / "gallery.json"
    stage = home / "imports"
    lock = threading.Lock()
    fetched = {}                            # source id -> {"t", "entries"} or {"t", "error"}
    local_cache = {}                        # (path, mtime_ns, size) -> card info of a local package

    # -------------------------------------------------------------- the lab's gallery sources
    def load_cfg():
        try:
            c = json.loads(cfg_path.read_text())
        except (OSError, json.JSONDecodeError):
            c = {}
        srcs = []
        for s in c.get("sources") or []:
            if isinstance(s, dict) and s.get("location"):
                loc = str(s["location"])
                srcs.append({"id": _source_id(loc), "location": loc, "kind": "index" if _is_url(loc) else "folder",
                             "label": str(s.get("label") or "")[:80] or None})
        return {"sources": srcs, "community_repo": str(c.get("community_repo") or "")}

    def source_view(s):
        out = dict(s)
        if s["kind"] == "folder":
            out["online"] = Path(s["location"]).is_dir()
        else:
            f = fetched.get(s["id"])
            out["fetched"] = (f or {}).get("t")
            out["error"] = (f or {}).get("error")
        out["label"] = s.get("label") or (Path(s["location"]).name if s["kind"] == "folder"
                                          else urllib.parse.urlparse(s["location"]).netloc)
        return out

    def source_or_404(sid):
        s = next((x for x in load_cfg()["sources"] if x["id"] == sid), None)
        if s is None:
            raise HTTPException(404, "no such gallery source")
        return s

    @app.get("/api/gallery/sources")
    def get_sources():
        c = load_cfg()
        return {"sources": [source_view(s) for s in c["sources"]], "community_repo": c["community_repo"]}

    @app.put("/api/gallery/sources")
    def put_sources(body: SourcesBody):
        out, seen = [], set()
        if len(body.sources) > MAX_SOURCES:
            raise HTTPException(400, f"at most {MAX_SOURCES} gallery sources")
        for s in body.sources:
            loc = str((s.get("location") if isinstance(s, dict) else s) or "").strip()
            label = str((s.get("label") if isinstance(s, dict) else "") or "").strip()[:80]
            if not loc:
                continue
            if _is_url(loc):
                if len(loc) > 2000 or not urllib.parse.urlparse(loc).netloc:
                    raise HTTPException(400, f"not a web address: {loc[:80]}")
            elif loc.lower().startswith(("file:", "ftp:", "data:", "javascript:")) or "://" in loc:
                raise HTTPException(400, "a gallery source is a folder on this computer or an http(s) address of an "
                                         "index")
            else:
                p = Path(loc).expanduser()
                if not p.is_absolute():
                    raise HTTPException(400, f"give the folder's full path: {loc[:80]}")
                loc = str(p)
            if loc in seen:
                continue
            seen.add(loc)
            out.append({"location": loc, **({"label": label} if label else {})})
        repo = load_cfg()["community_repo"] if body.community_repo is None else str(body.community_repo).strip()
        if repo and not _is_url(repo):
            raise HTTPException(400, "the community repository is an https:// address")
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps({"sources": out, "community_repo": repo[:300]}, indent=1))
        return get_sources()

    # -------------------------------------------------------------- staging a package for its preview
    def clean_stage():
        if not stage.is_dir():
            return
        now = time.time()
        for d in stage.iterdir():
            try:
                if d.is_dir() and now - d.stat().st_mtime > STAGE_KEEP_S:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass

    def staged(token):
        if not TOKEN.match(token or ""):
            raise HTTPException(404, "no such package preview")
        d = stage / token
        try:
            meta = json.loads((d / "meta.json").read_text())
            data = (d / "package.bawf").read_bytes()
        except (OSError, json.JSONDecodeError):
            raise HTTPException(404, "this package preview has expired: open the file again") from None
        return d, meta, data

    def preview_of(token, meta, data):
        res = pkg.inspect_package(data, meta.get("file"))
        out = pkg.preview(res)
        base = out["name"] if isinstance(out.get("name"), str) and out["name"].strip() else "Imported workflow"
        try:
            suggested = pkg.unique_name(workflows, wf_mod._clean_name(base[:wf_mod.MAX_NAME]), shared_workflow_dirs())
        except wf_mod.WorkflowError:
            suggested = "Imported workflow"
        return {"token": token, "source": meta.get("source"), "suggested_name": suggested, **out}

    def stage_package(data, file_name, source):
        clean_stage()
        token = uuid.uuid4().hex
        d = stage / token
        d.mkdir(parents=True, exist_ok=True)
        (d / "package.bawf").write_bytes(data)
        name = Path(str(file_name or "package.bawf")).name[:120] or "package.bawf"
        meta = {"file": name, "t": round(time.time(), 1), "source": source}
        (d / "meta.json").write_text(json.dumps(meta))
        return preview_of(token, meta, data)

    @app.post("/api/packages/preview")
    async def package_preview(request: Request, name: str = "package.bawf"):
        """The import preview of an uploaded .bawf (the file is the request body). Nothing is saved as a workflow."""
        n = request.headers.get("content-length")
        if n and n.isdigit() and int(n) > pkg.MAX_PACKAGE:
            raise HTTPException(413, f"the file is larger than {pkg.MAX_PACKAGE // 2 ** 20} MB: not a workflow package")
        buf = bytearray()
        async for chunk in request.stream():
            buf += chunk
            if len(buf) > pkg.MAX_PACKAGE:
                raise HTTPException(413, f"the file is larger than {pkg.MAX_PACKAGE // 2 ** 20} MB: not a workflow "
                                         "package")
        return stage_package(bytes(buf), name, {"kind": "file"})

    @app.get("/api/packages/{token}")
    def package_again(token: str):
        _, meta, data = staged(token)
        return preview_of(token, meta, data)

    @app.post("/api/packages/{token}/import")
    def package_import(token: str, body: ImportBody):
        d, meta, data = staged(token)
        try:
            wf = pkg.import_package(workflows, data, file_name=meta.get("file"), name=(body.name or "").strip() or None,
                                    extra_dirs=shared_workflow_dirs(), source=meta.get("source"))
        except pkg.PackageRefused as e:
            return JSONResponse({"detail": "This package cannot be imported: " + e.reasons[0], "refusals": e.reasons},
                                status_code=400)
        except wf_mod.WorkflowError as e:
            raise HTTPException(400, str(e)) from None
        shutil.rmtree(d, ignore_errors=True)
        return {"workflow": wf, "provenance": pkg.provenance(wf)}

    # -------------------------------------------------------------- export and publish
    def build(slug, body):
        try:
            wf = workflows.get(slug, shared_workflow_dirs())
        except wf_mod.WorkflowError as e:
            raise HTTPException(404, str(e)) from None
        try:
            data, rep = pkg.build_package(wf, author=body.author, license=body.license, include_sheet=body.sheet,
                                          include_figure_page=body.figure_page,
                                          run_dir=(wf.get("source") or {}).get("run_dir"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return wf, data, rep

    @app.post("/api/workflows/{slug}/export/preview")
    def export_preview(slug: str, body: ExportBody):
        wf, data, rep = build(slug, body)
        m = rep["manifest"]
        return {"filename": rep["filename"], "shared": rep["shared"], "removed": rep["removed"],
                "not_checked": rep["not_checked"], "steps": [pkg.step_text(s) for s in rep["workflow"].get("steps") or []],
                "placeholders": len(rep["placeholders"]), "bytes": len(data),
                "manifest": {k: v for k, v in m.items() if k != "files"}, "licenses": pkg.LICENSES,
                "has_sheet": bool((wf.get("sheet_template") or "").strip()), "has_figure_page": bool(wf.get("figure_page"))}

    @app.post("/api/workflows/{slug}/export")
    def export_package(slug: str, body: ExportBody):
        wf, data, rep = build(slug, body)
        sha = hashlib.sha256(data).hexdigest()
        pkg.save_mapping(home, wf["slug"], rep, sha)
        return Response(content=data, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{rep["filename"]}"', "X-Content-Type-Options": "nosniff"})

    @app.post("/api/workflows/{slug}/publish")
    def publish_package(slug: str, body: ExportBody):
        """The package, and how to submit it to the community repository: instructions only (nothing is uploaded)."""
        wf, data, rep = build(slug, body)
        sha = hashlib.sha256(data).hexdigest()
        pkg.save_mapping(home, wf["slug"], rep, sha)
        m = rep["manifest"]
        entry = {"name": m["name"], "description": m["description"], "assays": m["assays"], "author": m["author"],
                 "license": m["license"], "url": rep["filename"], "sha256": sha,
                 "validation": m["validation"] or "not validated"}
        repo = load_cfg()["community_repo"]
        where = repo or "the community workflows repository your lab uses (set its address under Settings › Lab › " \
                        "Community gallery)"
        steps = [f"Download {rep['filename']} (the button below). It is the same file as “Download for sharing…”, "
                 "sanitized as listed.",
                 f"Open {where} and fork it (or ask a maintainer for write access).",
                 f"Add {rep['filename']} next to the repository's index.json.",
                 "Add the entry below to index.json (a JSON list): the sha256 lets every lab check the file is the one "
                 "you submitted.",
                 "Open a pull request. Say what data you ran it on; a validation record is added only for a check "
                 "that is written up somewhere others can read.",
                 "Labs see it in their Community gallery once the index URL (the raw index.json) is one of their "
                 "sources."]
        return {"filename": rep["filename"], "sha256": sha, "bytes": len(data),
                "data": base64.b64encode(data).decode(), "index_entry": entry, "community_repo": repo,
                "steps": steps, "removed": rep["removed"], "shared": rep["shared"]}

    # -------------------------------------------------------------- the gallery
    def local_card(path, idx_entry=None):
        """A package in a local folder as a card: read and checked (cached by its file's size and time)."""
        try:
            st = path.stat()
        except OSError:
            return {"compatible": False, "compat": "the file is missing"}
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key not in local_cache:
            if st.st_size > pkg.MAX_PACKAGE:
                local_cache[key] = {"compatible": False, "compat": "the file is too large to be a workflow package"}
            else:
                data = path.read_bytes()
                res = pkg.inspect_package(data, path.name)
                m, w = res.get("manifest") or {}, res.get("workflow") or {}
                n_ops = len(pkg.recipe_ops(w.get("recipe")))
                local_cache[key] = {
                    "sha256": res["sha256"], "compatible": not res["refusals"],
                    "compat": res["refusals"][0] if res["refusals"] else
                    f"Compatible: {'its tool operation is' if n_ops == 1 else f'all {n_ops} tool operations are'} "
                    "known here",
                    "license": m.get("license"), "license_name": pkg.LICENSES.get(m.get("license") or ""),
                    "manifest_name": m.get("name"), "manifest_description": m.get("description"),
                    "manifest_author": m.get("author"), "manifest_assays": m.get("assays") or [],
                    "validation": res.get("validation") or [], "steps": len(w.get("steps") or []),
                    "custom_steps": len(res.get("custom") or []), "warnings": len(res.get("warnings") or []),
                    "thumbnail": ("data:image/png;base64," + base64.b64encode(res["thumbnail"]).decode())
                    if res.get("thumbnail") else None}
        c = dict(local_cache[key])
        if idx_entry and c.get("sha256") and c["sha256"] != idx_entry["sha256"]:
            c.update(compatible=False, compat="the file does not match the sha256 in the folder's index.json")
        return c

    def folder_cards(s):
        folder = Path(s["location"])
        if not folder.is_dir():
            return [], "the folder is not reachable (is the share mounted?)"
        cards = []
        idx = folder / "index.json"
        if idx.is_file():
            try:
                if idx.stat().st_size > INDEX_MAX:
                    raise IndexRefused(f"index.json is larger than {INDEX_MAX // 1024} KB")
                entries = parse_index(idx.read_bytes())
            except (IndexRefused, OSError) as e:
                return [], f"index.json was refused: {e}"
            root = folder.resolve()
            for k, e in enumerate(entries):
                card = {"id": str(k), **{x: e[x] for x in ("name", "description", "assays", "author", "license",
                                                            "sha256", "validation")}, "url": e["url"]}
                if _is_url(e["url"]):
                    card.update(compatible=None, compat="checked when you preview it (the package is on the web)",
                                remote=True)
                else:
                    p = (folder / e["url"]).resolve()
                    if not p.is_relative_to(root) or p.suffix != pkg.SUFFIX:
                        card.update(compatible=False, compat="its file is outside the folder or not a .bawf")
                    else:
                        lc = local_card(p, e)
                        lc.pop("sha256", None)
                        card.update({k2: v for k2, v in lc.items() if not k2.startswith("manifest_")})
                        card["license"] = card.get("license") or e.get("license")
                        card["validation"] = e["validation"] or lc.get("validation") or []
                        card["file"] = p.name
                cards.append(card)
            return cards, None
        for p in sorted(folder.glob(f"*{pkg.SUFFIX}"))[:200]:
            lc = local_card(p)
            cards.append({"id": f"file:{p.name}", "name": lc.get("manifest_name") or p.stem,
                          "description": lc.get("manifest_description") or "", "assays": lc.get("manifest_assays") or [],
                          "author": lc.get("manifest_author"), "file": p.name,
                          **{k: v for k, v in lc.items() if not k.startswith("manifest_")}})
        return cards, None

    def remote_cards(s):
        f = fetched.get(s["id"]) or {}
        out = []
        for k, e in enumerate(f.get("entries") or []):
            out.append({"id": str(k), **e, "compatible": None, "remote": True,
                        "compat": "checked when you preview it", "license": e.get("license")})
        return out

    @app.get("/api/gallery")
    def gallery():
        c = load_cfg()
        out = []
        for s in c["sources"]:
            sv = source_view(s)
            if s["kind"] == "folder":
                cards, err = folder_cards(s)
                sv["error"] = err
            else:
                cards = remote_cards(s)
            for card in cards:
                card["source"] = s["id"]
                card["validation_status"] = "validated" if card.get("validation") else "not validated"
            out.append({**sv, "packages": cards})
        return {"sources": out, "community_repo": c["community_repo"], "licenses": pkg.LICENSES}

    @app.post("/api/gallery/fetch")
    def gallery_fetch(body: FetchBody):
        s = source_or_404(body.source)
        if s["kind"] != "index":
            raise HTTPException(400, "only an index URL is fetched; a folder is read when the gallery opens")
        try:
            entries = parse_index(fetch(s["location"], limit=INDEX_MAX, timeout=INDEX_TIMEOUT_S))
        except FetchError as e:
            with lock:
                fetched[s["id"]] = {"t": time.time(), "error": f"Could not fetch the index: {e}"}
            raise HTTPException(502, f"Could not fetch the index: {e}") from None
        except IndexRefused as e:
            with lock:
                fetched[s["id"]] = {"t": time.time(), "error": f"The index was refused: {e}"}
            raise HTTPException(422, f"The index was refused: {e}") from None
        with lock:
            fetched[s["id"]] = {"t": time.time(), "entries": entries}
        return {"source": source_view(s), "packages": [dict(c, source=s["id"]) for c in remote_cards(s)]}

    @app.post("/api/gallery/preview")
    def gallery_preview(body: EntryBody):
        s = source_or_404(body.source)
        label = s.get("label") or s["location"]
        if s["kind"] == "folder":
            folder = Path(s["location"])
            if body.entry.startswith("file:"):
                p = (folder / body.entry[5:]).resolve()
                if not p.is_relative_to(folder.resolve()) or p.suffix != pkg.SUFFIX or not p.is_file():
                    raise HTTPException(404, "no such package in that folder")
                want, url = None, None
            else:
                cards, err = folder_cards(s)
                card = next((c for c in cards if c["id"] == body.entry), None)
                if card is None:
                    raise HTTPException(404, err or "no such package in that folder")
                want, url = card["sha256"], card["url"]
                p = None if _is_url(url) else (folder / url).resolve()
                if p is not None and (not p.is_relative_to(folder.resolve()) or not p.is_file()):
                    raise HTTPException(404, "the package's file is not in that folder")
            if p is not None:
                if p.stat().st_size > pkg.MAX_PACKAGE:
                    raise HTTPException(413, "the file is too large to be a workflow package")
                data, name = p.read_bytes(), p.name
            else:
                data, name = _fetch_package(url), Path(urllib.parse.urlparse(url).path).name
        else:
            f = fetched.get(s["id"]) or {}
            try:
                e = (f.get("entries") or [])[int(body.entry)]
            except (ValueError, IndexError):
                raise HTTPException(404, "fetch the index first (that entry is not known)") from None
            url = urllib.parse.urljoin(s["location"], e["url"])
            want = e["sha256"]
            data, name = _fetch_package(url), Path(urllib.parse.urlparse(url).path).name
        if want and hashlib.sha256(data).hexdigest() != want:
            raise HTTPException(422, "the package does not match the sha256 its index gives: it was changed after it "
                                     "was listed (not previewed)")
        return stage_package(data, name or "package.bawf", {"kind": s["kind"], "label": label, "id": s["id"]})

    def _fetch_package(url):
        try:
            return fetch(url, limit=pkg.MAX_PACKAGE, timeout=PACKAGE_TIMEOUT_S)
        except FetchError as e:
            raise HTTPException(502, f"Could not fetch the package: {e}") from None

    return {"load_cfg": load_cfg}
