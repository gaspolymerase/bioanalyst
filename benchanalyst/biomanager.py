"""The lab's BioManager: read its experiments, make analysis folders from them, and send results back.

BioManager (gaspolymerase/biomanager) keeps a lab's animals, experiments and notebook. Its API (/api/v1) signs a
program in with a token a person makes in BioManager (Settings → AI assistant & tokens, `bmt_…`); the token acts as
that person, with their permissions. This module talks to that API only, with the standard library:

    Connection.load(home) / save(home, url, token) / forget(home)     <home>/biomanager.json, readable by you only
    Client(url, token).me() / experiments(status) / experiment(id)    reads
    import_experiment(client, eid, root)                              a folder an analysis can read
    source_of(folder)                                                 the BioManager experiment a folder came from
    send_report(client, source, report_md, run_id, title)             a proposal: the person approves it in BioManager
    Sent.load(out_dir) / refresh_sent(client, out_dir)                what became of it: approved, and its page

Links both ways (BioManager 3.4.1 and later gives each record's page): fetching an experiment keeps where each animal,
its cage or tank and each step are in BioManager (SOURCE.json "links"), so the report links them; the page sent back
links each animal there and starts with a bioanalyst:// link (run_link) that opens this analysis in the app.

Nothing changes in BioManager without its person: results go back as a proposal (POST /api/v1/proposals), which they
review and approve there. The token is never written into a run, a log or the settings an analysis records.
"""

import csv
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CONFIG = "biomanager.json"
SOURCE = "SOURCE.json"
TOKEN_PREFIX = "bmt_"
USER_AGENT = "BioAnalyst/0.1"
APP = "BioAnalyst"
TIMEOUT = 20
MAX_PAGES = 20                       # 20 x 500 experiments is more than any lab keeps


class BioManagerError(Exception):
    """Something BioManager said no to, or could not be reached; `status` is the HTTP status (0: no answer)."""

    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ the connection (address and token)

def normalise_url(url):
    """The address BioManager is opened at, as typed or pasted: a scheme is added when missing, and anything from
    /api/ on (a pasted API link) and a trailing slash are dropped. A lab served under a path keeps it."""
    u = (url or "").strip()
    if not u:
        raise BioManagerError("Give the address you open BioManager at, like http://127.0.0.1:5000")
    if "://" not in u:
        u = ("http://" if re.match(r"^(localhost|127\.|\[::1\]|192\.168\.|10\.)", u) else "https://") + u
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise BioManagerError(f"Not a web address: {url}")
    path = p.path.split("/api/", 1)[0].rstrip("/")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, "", ""))


class Connection:
    """<home>/biomanager.json: {url, token, user, scope, checked}. Readable by you only (0600)."""

    @staticmethod
    def path(home):
        return Path(home) / CONFIG

    @classmethod
    def load(cls, home):
        try:
            d = json.loads(cls.path(home).read_text())
        except (OSError, json.JSONDecodeError):
            return None
        return d if isinstance(d, dict) and d.get("url") and d.get("token") else None

    @classmethod
    def save(cls, home, url, token, me=None, oauth=None):
        """oauth: {client_id, token_endpoint, refresh_token, expires_at} when the person signed in there
        (biomanager_oauth.py); the token then lasts an hour and is renewed with the refresh token."""
        home = Path(home)
        home.mkdir(parents=True, exist_ok=True)
        d = {"url": normalise_url(url), "token": token.strip(), "checked": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if oauth:
            d["oauth"] = oauth
        if me:
            d["user"] = {k: me.get(k) for k in ("username", "name", "role")}
            d["scope"] = (me.get("token") or {}).get("scope")
            d["token_name"] = (me.get("token") or {}).get("name")
        p = cls.path(home)
        tmp = p.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, p)
        os.chmod(p, 0o600)
        return d

    @classmethod
    def forget(cls, home):
        try:
            cls.path(home).unlink()
        except FileNotFoundError:
            pass

    @staticmethod
    def public(d):
        """What the page may see: never the token itself, only its first characters."""
        if not d:
            return {"connected": False}
        tok = d.get("token") or ""
        return {"connected": True, "url": d.get("url"), "user": d.get("user"), "scope": d.get("scope"),
                "token_name": d.get("token_name"), "token_hint": tok[:10] + "…" if tok else "", "checked": d.get("checked"),
                "signed_in": bool(d.get("oauth"))}


# ------------------------------------------------------------------ the API client

class Client:
    def __init__(self, url, token, timeout=TIMEOUT, renew=None):
        self.url = normalise_url(url)
        self.token = (token or "").strip()
        self.timeout = timeout
        self.renew = renew          # a signed-in connection: () -> a new token, once, when BioManager says 401
        if not self.token.startswith(TOKEN_PREFIX):
            raise BioManagerError("A BioManager API token starts with bmt_. Make one in BioManager: Settings → "
                                  "AI assistant & tokens.")

    @classmethod
    def from_home(cls, home):
        d = Connection.load(home)
        if not d:
            raise BioManagerError("Not connected to a BioManager yet. Connect in Settings → BioManager.", 409)
        if not d.get("oauth"):
            return cls(d["url"], d["token"])
        from . import biomanager_oauth as oauth      # signed in there: an hour's token, renewed (refresh token)
        d = oauth.fresh(home, d)
        return cls(d["url"], d["token"], renew=lambda: oauth.refresh(home, Connection.load(home) or d)["token"])

    def page_url(self, path):
        """A BioManager page (for links a person opens), e.g. /experiments/2."""
        return self.url + path

    def at(self, path):
        """A page address BioManager gave (a path from its own root, which already holds any path the lab is
        served under), as a full address; a full address stays as it is."""
        if not path:
            return ""
        if "://" in path:
            return path
        p = urllib.parse.urlsplit(self.url)
        return urllib.parse.urlunsplit((p.scheme, p.netloc, "", "", "")) + path

    def _call(self, method, path, params=None, body=None):
        try:
            return self._call_once(method, path, params, body)
        except BioManagerError as e:
            if e.status != 401 or self.renew is None:
                raise
            self.token, self.renew = self.renew(), None     # renewed once; a second 401 is BioManager's answer
            return self._call_once(method, path, params, body)

    def _call_once(self, method, path, params=None, body=None):
        url = f"{self.url}/api/v1{path}"
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/json", "User-Agent": USER_AGENT,
            **({"Content-Type": "application/json"} if data is not None else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise BioManagerError(self._said(e), e.code) from None
        except urllib.error.URLError as e:
            raise BioManagerError(f"BioManager didn't answer at {self.url} ({getattr(e, 'reason', e)}). Is it "
                                  "running, and is this the address you open it at?") from None
        except TimeoutError:
            raise BioManagerError(f"BioManager at {self.url} took more than {self.timeout} s to answer.") from None
        except OSError as e:
            raise BioManagerError(f"BioManager didn't answer at {self.url} ({e}).") from None
        try:
            return json.loads(raw or b"null")
        except json.JSONDecodeError:
            raise BioManagerError(f"{self.url} answered, but not as BioManager does. Is this the address you open "
                                  "BioManager at?") from None

    def _said(self, e):
        try:
            msg = json.loads(e.read() or b"{}").get("error")
        except (json.JSONDecodeError, AttributeError, OSError):
            msg = None
        if e.code == 401:
            return ("BioManager didn't accept this token: check it was copied whole, and that it hasn't been revoked "
                    "or expired (Settings → AI assistant & tokens in BioManager).")
        if e.code == 404 and not msg:
            return f"No BioManager API at {self.url}/api/v1. Is this the address you open BioManager at?"
        return msg or f"BioManager answered {e.code}."

    def get(self, path, **params):
        return self._call("GET", path, params=params)

    def post(self, path, body):
        return self._call("POST", path, body=body)

    # ------------------------------------------------------------------ reads
    def me(self):
        return self.get("/me")

    def connect(self):
        """/me, trying the server's root too when the address pasted was one of its pages (…/home): the client
        keeps the address that answered."""
        try:
            return self.me()
        except BioManagerError as e:
            p = urllib.parse.urlsplit(self.url)
            if e.status != 404 or not p.path:
                raise
            first = self.url
            self.url = urllib.parse.urlunsplit((p.scheme, p.netloc, "", "", ""))
            try:
                return self.me()
            except BioManagerError:
                self.url = first
                raise e from None

    def experiments(self, status="all"):
        out, after = [], None
        for _ in range(MAX_PAGES):
            page = self.get("/experiments", status=status, limit=500, after=after)
            out += page.get("data") or []
            nxt = page.get("next")
            if not nxt:
                break
            after = urllib.parse.parse_qs(urllib.parse.urlsplit(nxt).query).get("after", [None])[0]
            if after is None:
                break
        for e in out:
            e["readout"] = readout_label(e.get("readout"))
            e["url"] = self.page_url(f"/experiments/{e['id']}")
        return out

    def experiment(self, eid):
        e = self.get(f"/experiments/{int(eid)}")
        e["url"] = self.at(e.get("url")) or self.page_url(f"/experiments/{int(eid)}")
        return e

    def projects(self):
        """The lab's projects and folders, each after the one it is in (BioManager 2.16 and later; an older
        BioManager has none, and answers an empty list here)."""
        try:
            return self.get("/projects").get("data") or []
        except BioManagerError as e:
            if e.status == 404:
                return []
            raise


def readout_label(raw):
    """The list's readout is BioManager's stored JSON string; its label (or key) is enough for a list."""
    if not raw:
        return ""
    if isinstance(raw, dict):
        d = raw
    else:
        try:
            d = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return str(raw)
    if not isinstance(d, dict):
        return str(raw)
    if d.get("key") == "derived":
        return {"tumour_lw": "Tumour volume (L × W² / 2)", "tumour_lwh": "Tumour volume (L × W × H × π/6)",
                "delta_ct": "ΔCt", "delta_delta_ct": "ΔΔCt", "fold_change": "Fold change",
                "percent_of_baseline": "% of baseline", "blank_subtracted": "Blank-subtracted"}.get(
                    d.get("formula"), d.get("formula") or "")
    return d.get("label") or d.get("key") or ""


def summary(e):
    """The facts the page shows about one experiment, from GET /experiments/{id}."""
    page = e.get("page") or {}
    table = page.get("table") or {}
    subjects = page.get("subjects") or []
    groups = {}
    for s in subjects:
        g = s.get("group") or "(no group)"
        groups[g] = groups.get(g, 0) + (0 if s.get("left_out") else 1)
    ro = page.get("readout") or {}
    return {"id": e.get("id"), "name": e.get("name"), "status": e.get("status"), "owner": e.get("owner"),
            "database": page.get("db_label") or e.get("database"), "start_date": e.get("start_date"),
            "end_date": e.get("end_date"), "description": e.get("description") or "", "url": e.get("url"),
            "noun": page.get("nouns") or "animals", "n_subjects": len(subjects),
            "groups": [{"name": g, "n": n} for g, n in groups.items()],
            "readout": {"label": ro.get("label") or "", "unit": ro.get("unit") or "",
                        "inputs": [i.get("label") for i in ro.get("inputs") or []]},
            "reading_days": len(table.get("dates") or []), "dates": table.get("dates") or [],
            "measures": [{"label": m.get("label"), "unit": m.get("unit"), "days": len((m.get("table") or {}).get("dates") or [])}
                         for m in page.get("measures") or []],
            "plan": e.get("plan") or page.get("plan") or "", "planned_test": page.get("planned_test_label") or "",
            "folder": e.get("folder")}


def folder_path(e):
    """The names from an experiment's project down to its folder in BioManager ([] when it is in none)."""
    f = (e or {}).get("folder") or {}
    return [str(x) for x in f.get("path") or [] if str(x).strip()]


# ------------------------------------------------------------------ an experiment as an analysis folder

def _slug(text, n=48):
    s = re.sub(r"[^A-Za-z0-9]+", "-", text or "").strip("-")
    return (s[:n].rstrip("-") or "experiment")


def _col(label, unit):
    base = re.sub(r"[^A-Za-z0-9]+", "_", label or "value").strip("_").lower() or "value"
    u = {"mm³": "mm3", "µl": "ul", "μl": "ul", "%": "pct"}.get(unit or "", re.sub(r"[^A-Za-z0-9]+", "", unit or ""))
    return f"{base}_{u.lower()}" if u else base


def _animal(label):
    """BioManager shows a mouse as #40; a table keeps 40 (a leading # reads as a comment to R and to many readers)."""
    return str(label or "").lstrip("#").strip()


def _write_table(path, table, readout, subjects_by_key):
    """One row per animal and reading day: animal, group, sex, day, date, then the readout (or, for a readout
    BioManager works out, the values it is worked out from, as measured). Returns the number of rows written."""
    dates, days = table.get("dates") or [], table.get("days") or []
    inputs = readout.get("inputs") or []
    in_cols = [(i.get("key"), _col(i.get("key") or i.get("label"), i.get("unit"))) for i in inputs]
    val_col = _col(readout.get("label") or "value", readout.get("unit"))
    if readout.get("key") == "body_weight":
        val_col = "weight_g"
    head = ["animal", "group", "sex", "day", "date"] + ([c for _, c in in_cols] if in_cols else [val_col])
    n = 0
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        for row in table.get("rows") or []:
            subj = subjects_by_key.get(row.get("key"), {})
            for i, d in enumerate(dates):
                vals = row.get("values") or []
                ins = row.get("inputs") or []
                if in_cols:
                    got = ins[i] if i < len(ins) and isinstance(ins[i], dict) else {}
                    cells = [got.get(k) for k, _ in in_cols]
                else:
                    cells = [vals[i] if i < len(vals) else None]
                if all(c in (None, "") for c in cells):
                    continue
                w.writerow([_animal(row.get("label")), row.get("group") or "", subj.get("sex") or row.get("sex") or "",
                            days[i] if i < len(days) else "", d] + ["" if c is None else c for c in cells])
                n += 1
    return n


def _sheet(e, page, files, client_url):
    ro = page.get("readout") or {}
    subjects = page.get("subjects") or []
    nouns = page.get("nouns") or "animals"
    lines = [f"# {e.get('name')}", ""]
    who = f", run by {e.get('owner')}" if e.get("owner") else ""
    lines += [f"From BioManager ({client_url}), experiment {e.get('id')} in {page.get('db_label') or e.get('database')}"
              f"{who}; started {e.get('start_date') or '(no start date)'}, status {e.get('status')}.", ""]
    if folder_path(e):
        lines += [f"In BioManager it is kept in {' › '.join(folder_path(e))}.", ""]
    if e.get("description"):
        lines += [e["description"].strip(), ""]
    if (e.get("plan") or "").strip():
        lines += ["Plan: " + e["plan"].strip(), ""]
    if ro:
        unit = f", in {ro['unit']}" if ro.get("unit") else ""
        lines += [f"Readout: {ro.get('label') or ro.get('key')}{unit}."]
        if ro.get("description"):
            lines += [ro["description"]]
        if ro.get("inputs"):
            lines += ["BioManager keeps what was measured for it: " +
                      ", ".join(f"{i.get('label')} ({i.get('unit')})" if i.get("unit") else i.get("label")
                                for i in ro["inputs"]) + "; the files below give those, as measured."]
        if ro.get("per_group") and ro.get("control"):
            lines += [f"Control group: {ro['control']}."]
        lines += [""]
    groups = {}
    for s in subjects:
        if not s.get("left_out"):
            groups[s.get("group") or "(no group)"] = groups.get(s.get("group") or "(no group)", 0) + 1
    if groups:
        lines += ["Groups: " + ", ".join(f"{g} ({n} {nouns})" for g, n in groups.items()) + "."]
    left = [s for s in subjects if s.get("left_out")]
    if left:
        lines += ["Left out in BioManager: " + "; ".join(f"{s.get('label')} ({s.get('left_out')})" for s in left) + "."]
    if page.get("planned_test_label"):
        lines += [f"Planned test: {page['planned_test_label']}."]
    if page.get("readout_day"):
        lines += [f"Main readout day: day {page['readout_day']}."]
    steps = page.get("steps") or []
    if steps:
        lines += ["", "What was done (BioManager's steps):"]
        for st in steps:
            bits = [st.get("kind_label") or st.get("kind") or "", st.get("agent") or "", st.get("dose") or "",
                    st.get("route") or ""]
            when = st.get("days_label") or ""
            grp = f" ({st['group']})" if st.get("group") else ""
            lines += [f"- {when}: " + " ".join(b for b in bits if b).strip() + grp]
    lines += ["", "Day 1 is the experiment's start date, as BioManager counts days. Animals are named by their "
                  "BioManager ID (#40 there is 40 here).", "", "Files:"]
    lines += [f"- `{name}`: {what}" for name, what in files]
    lines += ["", f"This folder is made from BioManager by {APP}; fetching the experiment again rewrites these files. "
                  "Put your own notes in `notes.md`.", ""]
    return "\n".join(lines)


def import_experiment(client, eid, root):
    """Write BioManager experiment `eid` into <root>/<id>-<name>/: experiment.md (the sheet an analysis reads),
    the readings as CSV (the main readout, and each other measure), animals.csv, and SOURCE.json. Returns
    {folder, files, rows}."""
    e = client.experiment(eid)
    page = e.get("page") or {}
    root = Path(root)
    folder = root / f"{int(e['id'])}-{_slug(e.get('name'))}"
    folder.mkdir(parents=True, exist_ok=True)
    subjects = page.get("subjects") or []
    by_key = {s.get("key"): s for s in subjects}
    files, rows = [], {}

    ro = page.get("readout") or {}
    table = page.get("table") or {}
    tumour = (ro.get("formula") or "").startswith("tumour_")
    main = "measurements.csv" if tumour or ro.get("inputs") else "readings.csv"
    if table.get("dates"):
        rows[main] = _write_table(folder / main, table, ro, by_key)
        what = ("one row per " + (page.get("noun") or "animal") + " and reading day: " +
                (", ".join(f"{i.get('label')} in {i.get('unit')}" for i in ro.get("inputs") or []) or
                 f"{ro.get('label') or 'the readout'}{(' in ' + ro['unit']) if ro.get('unit') else ''}"))
        files.append((main, what))
    for m in page.get("measures") or []:
        t = m.get("table") or {}
        if not t.get("dates"):
            continue
        name = f"measure-{_slug(m.get('label'), 32).lower()}.csv"
        rows[name] = _write_table(folder / name, t, {**m, "key": m.get("key")}, by_key)
        files.append((name, f"another measure, {m.get('label')}{(' in ' + m['unit']) if m.get('unit') else ''}, "
                            "one row per animal and day"))

    with open(folder / "animals.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["animal", "group", "sex", "genotype", "housing", "age_on_day_1", "left_out", "note"])
        for s in subjects:
            w.writerow([_animal(s.get("label")), s.get("group") or "", s.get("sex") or "", s.get("genotype") or "",
                        s.get("housing") or "", s.get("age") or "", s.get("left_out") or "", s.get("note") or ""])
    files.append(("animals.csv", f"the {page.get('nouns') or 'animals'}: group, sex, genotype, cage or tank, age on "
                                 "day 1, and any left out"))

    (folder / "experiment.md").write_text(_sheet(e, page, files, client.url))
    links = record_links(client, page)
    source = {"source": "biomanager", "server": client.url, "experiment": int(e["id"]), "name": e.get("name"),
              "database": e.get("database"), "owner": e.get("owner"), "status": e.get("status"),
              "readout": ro.get("key"), "url": e.get("url"), "updated_at": e.get("updated_at"),
              "folder": e.get("folder"),
              "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": [n for n, _ in files], "rows": rows,
              "links": links}
    (folder / SOURCE).write_text(json.dumps(source, indent=1))
    return {"folder": str(folder), "files": [n for n, _ in files], "rows": rows, "experiment": source}


def record_links(client, page):
    """Where each animal (by the ID the analysis files use: #40 is 40), its housing and each step are in BioManager,
    as full addresses: {"animals": {"40": {"label", "group", "url", "housing", "housing_url"}}, "steps": [{"label",
    "url"}]}. Empty where BioManager gives no address (before 3.4.1)."""
    animals = {}
    for sub in page.get("subjects") or []:
        if not sub.get("url"):
            continue
        animals[_animal(sub.get("label"))] = {
            "label": sub.get("label") or "", "group": sub.get("group") or "", "url": client.at(sub["url"]),
            "housing": sub.get("housing") or "", "housing_url": client.at(sub.get("housing_url") or "")}
    steps = []
    for st in page.get("steps") or []:
        if not st.get("url"):
            continue
        what = " ".join(b for b in (st.get("kind_label") or st.get("kind") or "", st.get("agent") or "",
                                     st.get("dose") or "", st.get("route") or "") if b).strip()
        when = str(st.get("days_label") or "")
        if re.fullmatch(r"[\d\s,–-]+", when):                       # "3, 10" as BioManager writes several days
            when = ("Day " if re.fullmatch(r"\d+", when.strip()) else "Days ") + when.strip()
        steps.append({"label": f"{when}: {what}" if when else what, "group": st.get("group") or "",
                      "url": client.at(st["url"])})
    return {"animals": animals, "steps": steps}


def source_of(folder):
    """The BioManager experiment a data folder was made from (its SOURCE.json), or None."""
    if not folder:
        return None
    try:
        d = json.loads((Path(folder) / SOURCE).read_text())
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    return d if isinstance(d, dict) and d.get("source") == "biomanager" and d.get("experiment") else None


# ------------------------------------------------------------------ results back, as a proposal

_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]*)\)")
_FRONT = re.compile(r"\A---\n.*?\n---\n", re.S)


def run_link(source, run_id):
    """bioanalyst://run/<id>?experiment=<id>&server=<address>: opens this analysis in the app (desktop/src-tauri/src/
    links.rs). A run id is only unique on one computer, so the link names the experiment and the BioManager too."""
    q = urllib.parse.urlencode({"experiment": int(source.get("experiment") or 0),
                                "server": normalise_url(source.get("server") or "")})
    return f"bioanalyst://run/{urllib.parse.quote(str(run_id), safe='')}?{q}"


_CELL_HEAD = re.compile(r"^\s*(animal|animals|mouse|mice|fish|subject|subjects|animal id|mouse id|id)\s*$", re.I)
_NAMED = re.compile(r"(?<![\w\[/#])(#|(?:[Mm]ouse|[Aa]nimal|[Ff]ish) )(\d+)\b(?!\]\()")


def link_animals(md, animals, url_of=lambda a: a["url"]):
    """Markdown with each animal BioManager has an address for linked to it: #40, "mouse 40" or "animal 40" in the
    text, and the cells of a table's animal column. Code, existing links and other numbers are left alone."""
    if not animals:
        return md
    out, in_code, animal_col = [], False, None
    lines = (md or "").split("\n")
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        if line.lstrip().startswith("|"):
            cells = line.strip().strip("|").split("|")
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if animal_col is None and re.match(r"^\|?\s*:?-{2,}", nxt):        # a header row
                animal_col = next((k for k, c in enumerate(cells) if _CELL_HEAD.match(c)), -1)
            elif animal_col is not None and animal_col >= 0 and animal_col < len(cells) \
                    and not re.match(r"^\s*:?-{2,}", cells[0]):
                key = cells[animal_col].strip().lstrip("#")
                if key in animals and "](" not in cells[animal_col]:
                    cells[animal_col] = f" [{cells[animal_col].strip()}]({url_of(animals[key])}) "
                    line = "|" + "|".join(cells) + "|"
        else:
            animal_col = None
        line = _NAMED.sub(lambda m: f"[{m.group(0)}]({url_of(animals[m.group(2)])})" if m.group(2) in animals
                          else m.group(0), line)
        out.append(line)
    return "\n".join(out)


def _path_only(url):
    """A BioManager address as its path, for a link on one of its own pages (it opens in the app's own tab)."""
    p = urllib.parse.urlsplit(url or "")
    return urllib.parse.urlunsplit(("", "", p.path, p.query, p.fragment)) if p.netloc else (url or "")


def report_for_notebook(report_md, source, run_id):
    """The report as a notebook page's Markdown: local figure files can't be shown in BioManager, so each becomes
    a line naming it; a header says where the page came from and links back to the analysis in the app; each animal
    is linked to its row in BioManager."""
    body = _FRONT.sub("", report_md or "").strip()
    body = _IMAGE.sub(lambda m: f"*(Figure: {m.group(1) or Path(m.group(2)).name}, kept with the analysis in {APP})*",
                      body)
    body = link_animals(body, ((source.get("links") or {}).get("animals") or {}), lambda a: _path_only(a["url"]))
    head = (f"Analysis of [{source.get('name')}]({source.get('url')}) by {APP} (run {run_id}). Every number below was "
            "computed by a tested step of the analysis and can be traced to its inputs there. "
            f"[Open in {APP}]({run_link(source, run_id)}) (on the computer that made it).")
    return head + "\n\n" + body + "\n"


SENT = "biomanager_sent.json"
_OPEN = ("pending", "applying")


class Sent:
    """<run>/biomanager_sent.json: the proposal a run's report went back as, and what became of it."""

    @staticmethod
    def load(out_dir):
        try:
            d = json.loads((Path(out_dir) / SENT).read_text())
        except (OSError, json.JSONDecodeError):
            return None
        return d if isinstance(d, dict) and d.get("id") else None

    @staticmethod
    def save(out_dir, proposal, server=None):
        old = Sent.load(out_dir) or {}
        d = {**old, **{k: proposal.get(k) for k in ("id", "status", "review_url", "reason", "page_url")
                       if proposal.get(k) is not None}}
        d.setdefault("sent_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
        if server:
            d["server"] = normalise_url(server)
        d["checked"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        tmp = Path(out_dir) / (SENT + ".tmp")
        tmp.write_text(json.dumps(d, indent=1))
        tmp.replace(Path(out_dir) / SENT)
        return d


def refresh_sent(client, out_dir):
    """Ask BioManager what became of the run's proposal while it waits (or is approved without its page known yet):
    its status, the reason when it was sent back, and the page it made once approved (BioManager 3.4.1 and later).
    Returns the record; a BioManager that can't be reached leaves it as it was."""
    d = Sent.load(out_dir)
    if not d or (d.get("status") not in _OPEN and not (d.get("status") == "approved" and not d.get("page_url"))):
        return d
    if d.get("server") and normalise_url(d["server"]) != client.url:
        return d
    try:
        p = client.get(f"/proposals/{int(d['id'])}")
    except BioManagerError:
        return d
    page = next((m.get("url") for m in p.get("made") or [] if m.get("table") == "notebook_pages" and m.get("url")),
                None)
    return Sent.save(out_dir, {"status": p.get("status"), "reason": p.get("reason"),
                               "page_url": client.at(page) if page else None})


def send_report(client, source, report_md, run_id, title=None):
    """Propose a new notebook page holding the report. The person reviews and approves it in BioManager; nothing
    changes there before. Returns BioManager's answer ({id, status, review_url, errors, ...})."""
    if int(source.get("experiment") or 0) <= 0:
        raise BioManagerError("This analysis didn't come from a BioManager experiment.")
    if normalise_url(source.get("server") or "") != client.url:
        raise BioManagerError(f"This analysis came from the BioManager at {source.get('server')}, but this computer "
                              f"is connected to {client.url}.", 409)
    title = title or f"Analysis: {source.get('name')}"
    change = {"action": "notebook_page_new",
              "fields": {"title": title[:200], "body": report_for_notebook(report_md, source, run_id), "kind": "note",
                         "tags": ["analysis"]},
              "evidence": f"{APP} run {run_id}: its report (report.md)"}
    return client.post("/proposals", {"summary": f"{APP}: the analysis of “{source.get('name')}”", "source": APP,
                                      "changes": [change]})
