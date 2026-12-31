"""Connect to the lab's BioManager by signing in there, instead of pasting a token (BioManager's app/oauth.py).

OAuth 2.1 with PKCE, BioAnalyst as a public client on a loopback address (RFC 8252):

    start(url, redirect_uri)        discover BioManager's endpoints, register BioAnalyst (POST /oauth/register), and
                                    answer the sign-in page to open; the verifier waits here (ten minutes)
    finish(home, state, code, iss)  BioManager sent the browser back with a code: exchange it (POST /oauth/token),
                                    check the token on /api/v1/me, keep it (biomanager.json, 0600)
    refresh(home, conn)             the access token lasts an hour; the refresh token (90 days) gets a new pair

The token BioManager gives is a Read and propose token named "BioAnalyst" in its Settings, the same as one a person
makes and pastes: it reads what they may see and proposes reports they approve there. Revoking it there ends the
connection. The redirect address is BioAnalyst's own server as the browser reaches it (127.0.0.1 and its port, or
the desktop app's tunnel to a lab server), so the code never passes through anything else.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .biomanager import APP, TIMEOUT, USER_AGENT, BioManagerError, Client, Connection, normalise_url

PENDING_FOR = 600            # seconds a sign-in may take
REFRESH_BEFORE = 120         # renew this long before the access token runs out
SCOPE = "propose"
_pending: dict[str, dict] = {}
_lock = threading.Lock()
_renewing = threading.Lock()  # one renewal at a time: BioManager takes each refresh token once


def _origin(url):
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _http(method, url, *, form=None, body=None):
    data, headers = None, {"Accept": "application/json", "User-Agent": USER_AGENT}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read() or b"{}")
        except (json.JSONDecodeError, OSError):
            d = {}
        raise BioManagerError(d.get("error_description") or d.get("error") or f"BioManager answered {e.code}.",
                              e.code) from None
    except (urllib.error.URLError, OSError) as e:
        raise BioManagerError(f"BioManager didn't answer at {_origin(url)} ({getattr(e, 'reason', e)}).") from None
    try:
        return json.loads(raw or b"null")
    except json.JSONDecodeError:
        raise BioManagerError(f"{_origin(url)} answered, but not as BioManager does.") from None


def discover(url):
    """BioManager's sign-in endpoints (RFC 8414), all on the address the person gave: a token is only ever sent there."""
    base = normalise_url(url)
    try:
        meta = _http("GET", base + "/.well-known/oauth-authorization-server")
    except BioManagerError as e:
        if e.status == 404:
            raise BioManagerError("This BioManager has no sign-in for apps (a newer BioManager has it). Update it, or "
                                  "paste a token instead.", 404) from None
        raise
    if not isinstance(meta, dict):
        raise BioManagerError(f"{base} answered, but not as BioManager does.")
    ends = {k: meta.get(k) for k in ("authorization_endpoint", "token_endpoint", "registration_endpoint")}
    if not all(isinstance(v, str) for v in ends.values()):
        raise BioManagerError("BioManager's sign-in is missing a part (authorize, token or register).")
    if any(_origin(v) != _origin(base) for v in ends.values()):
        raise BioManagerError("BioManager's sign-in points at another address; connect with a token instead.")
    if "S256" not in (meta.get("code_challenge_methods_supported") or []):
        raise BioManagerError("BioManager's sign-in does not offer PKCE (S256).")
    return {"url": base, "issuer": meta.get("issuer") or base, **ends}


def _verifier():
    v = secrets.token_urlsafe(64)[:96]
    return v, base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")


def _forget_old(now):
    for k in [k for k, p in _pending.items() if p["at"] < now - PENDING_FOR]:
        del _pending[k]


def start(url, redirect_uri):
    """The sign-in page to open: BioManager asks the person (signed in there) whether BioAnalyst may connect."""
    host = urllib.parse.urlsplit(redirect_uri).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise BioManagerError("Signing in works when BioAnalyst is opened at 127.0.0.1 (the desktop app, or "
                              "bioanalyst web on this computer). Paste a token instead.", 400)
    ends = discover(url)
    reg = _http("POST", ends["registration_endpoint"], body={
        "client_name": APP, "redirect_uris": [redirect_uri], "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": SCOPE})
    if not isinstance(reg, dict) or not reg.get("client_id"):
        raise BioManagerError("BioManager did not register BioAnalyst.")
    verifier, challenge = _verifier()
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _lock:
        _forget_old(now)
        _pending[state] = {"at": now, "verifier": verifier, "client_id": reg["client_id"], "redirect_uri": redirect_uri,
                           **ends}
    q = {"response_type": "code", "client_id": reg["client_id"], "redirect_uri": redirect_uri, "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256", "scope": SCOPE}
    sep = "&" if urllib.parse.urlsplit(ends["authorization_endpoint"]).query else "?"
    return {"authorize_url": ends["authorization_endpoint"] + sep + urllib.parse.urlencode(q), "state": state}


def _save(home, ends, client_id, tok):
    if not isinstance(tok, dict) or not str(tok.get("access_token", "")).startswith("bmt_"):
        raise BioManagerError("BioManager did not give a token.")
    client = Client(ends["url"], tok["access_token"])
    me = client.connect()
    oauth = {"client_id": client_id, "token_endpoint": ends["token_endpoint"], "refresh_token": tok.get("refresh_token"),
             "expires_at": time.time() + float(tok.get("expires_in") or 3600)}
    return Connection.save(home, client.url, tok["access_token"], me, oauth=oauth)


def finish(home, state, code=None, iss=None, error=None, error_description=None):
    """The browser came back from BioManager: exchange the code for a token and keep it."""
    with _lock:
        _forget_old(time.time())
        p = _pending.pop(state or "", None)
    if p is None:
        raise BioManagerError("This sign-in is not one BioAnalyst started, or it took more than ten minutes. Start "
                              "it again from Settings › BioManager.", 400)
    if error:
        raise BioManagerError("You said no in BioManager, so nothing was connected." if error == "access_denied"
                              else f"BioManager said: {error_description or error}.", 400)
    if iss and iss.rstrip("/") != str(p["issuer"]).rstrip("/"):
        raise BioManagerError("The answer came from another server than the one asked; nothing was kept.", 400)
    if not code:
        raise BioManagerError("BioManager sent no code back.", 400)
    tok = _http("POST", p["token_endpoint"], form={"grant_type": "authorization_code", "code": code,
                                                    "redirect_uri": p["redirect_uri"], "client_id": p["client_id"],
                                                    "code_verifier": p["verifier"]})
    return _save(home, p, p["client_id"], tok)


def refresh(home, conn):
    """A new access token from the refresh token; the connection as saved. Raises when BioManager ended it."""
    with _renewing:
        now = Connection.load(home)
        o = (now or {}).get("oauth") or {}
        if now and now.get("token") != conn.get("token") and float(o.get("expires_at") or 0) > time.time() + REFRESH_BEFORE:
            return now                                  # renewed meanwhile (another request): use that one
        return _refresh(home, now or conn)


def _refresh(home, conn):
    o = conn.get("oauth") or {}
    if not o.get("refresh_token"):
        raise BioManagerError("The connection to BioManager has run out. Connect again in Settings › BioManager.", 401)
    try:
        tok = _http("POST", o["token_endpoint"], form={"grant_type": "refresh_token", "refresh_token": o["refresh_token"],
                                                       "client_id": o["client_id"]})
    except BioManagerError as e:
        if e.status in (400, 401):
            raise BioManagerError("BioManager ended this connection (revoked there, or unused for 90 days). Connect "
                                  "again in Settings › BioManager.", 401) from None
        raise
    return _save(home, {"url": conn["url"], "token_endpoint": o["token_endpoint"]}, o["client_id"], tok)


def fresh(home, conn):
    """The connection with an access token that is good for a while yet (renewed when it is near its end)."""
    o = (conn or {}).get("oauth")
    if o and float(o.get("expires_at") or 0) < time.time() + REFRESH_BEFORE:
        return refresh(home, conn)
    return conn
