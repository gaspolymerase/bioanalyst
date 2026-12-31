"""Connecting to BioManager by signing in there (benchanalyst/biomanager_oauth.py), against a fake BioManager that
answers its OAuth endpoints (app/oauth.py) and /api/v1 as BioManager does: PKCE checked, a code used once, the
access token an hour, the refresh token rotated on each use."""
import base64
import hashlib
import json
import os
import secrets
import stat
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from benchanalyst import biomanager as B
from benchanalyst import biomanager_oauth as OA
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class FakeLab:
    """BioManager with app sign-in; the person is signed in there and presses Allow (or Deny)."""

    def __init__(self, deny=False, foreign_token_endpoint=False):
        self.clients, self.codes, self.access, self.refresh = {}, {}, {}, {}
        self.deny, self.refreshes, self.revoked = deny, 0, False
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, headers=()):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def body(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b""
                if self.headers.get("Content-Type", "").startswith("application/json"):
                    return json.loads(raw or b"{}")
                return dict(urllib.parse.parse_qsl(raw.decode()))

            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if u.path == "/.well-known/oauth-authorization-server":
                    tok = "http://evil.example/oauth/token" if foreign_token_endpoint else fake.url + "/oauth/token"
                    return self.send(200, {"issuer": fake.url, "authorization_endpoint": fake.url + "/oauth/authorize",
                                           "token_endpoint": tok, "registration_endpoint": fake.url + "/oauth/register",
                                           "code_challenge_methods_supported": ["S256"]})
                if u.path == "/oauth/authorize":
                    c = fake.clients.get(q.get("client_id"))
                    assert c and q["redirect_uri"] in c and q["code_challenge_method"] == "S256"
                    if fake.deny:
                        back = {"error": "access_denied", "state": q["state"], "iss": fake.url}
                    else:
                        code = secrets.token_urlsafe(16)
                        fake.codes[code] = (q["client_id"], q["redirect_uri"], q["code_challenge"])
                        back = {"code": code, "state": q["state"], "iss": fake.url}
                    self.send_response(302)
                    self.send_header("Location", q["redirect_uri"] + "?" + urllib.parse.urlencode(back))
                    self.end_headers()
                    return
                who = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if who not in fake.access or fake.access[who] < time.time():
                    return self.send(401, {"error": "expired"})
                if u.path == "/api/v1/me":
                    return self.send(200, {"username": "alex", "name": "Alex Rivera", "role": "member",
                                           "token": {"name": "BioAnalyst", "scope": "propose"}})
                if u.path == "/api/v1/experiments":
                    return self.send(200, {"data": [], "next": None})
                return self.send(404, {"error": "Not found."})

            def issue(self, client_id):
                a, r = "bmt_" + secrets.token_urlsafe(12), "bmr_" + secrets.token_urlsafe(12)
                fake.access[a] = time.time() + 3600
                fake.refresh[r] = client_id
                return self.send(200, {"access_token": a, "token_type": "Bearer", "expires_in": 3600,
                                       "refresh_token": r, "scope": "propose"})

            def do_POST(self):
                d = self.body()
                if self.path == "/oauth/register":
                    cid = "bmc_" + secrets.token_urlsafe(8)
                    fake.clients[cid] = d["redirect_uris"]
                    fake.registered = d
                    return self.send(201, {"client_id": cid, "token_endpoint_auth_method": "none"})
                if self.path == "/oauth/token":
                    if d.get("grant_type") == "authorization_code":
                        got = fake.codes.pop(d.get("code"), None)
                        if not got or got[0] != d.get("client_id") or got[1] != d.get("redirect_uri"):
                            return self.send(400, {"error": "invalid_grant"})
                        v = d.get("code_verifier", "")
                        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
                        if ch != got[2]:
                            return self.send(400, {"error": "invalid_grant", "error_description": "verifier"})
                        return self.issue(got[0])
                    if d.get("grant_type") == "refresh_token":
                        fake.refreshes += 1
                        cid = fake.refresh.pop(d.get("refresh_token"), None)     # each refresh token once
                        if fake.revoked or cid != d.get("client_id"):
                            return self.send(400, {"error": "invalid_grant"})
                        time.sleep(0.05)
                        return self.issue(cid)
                return self.send(404, {"error": "Not found."})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def lab():
    f = FakeLab()
    yield f
    f.close()


def sign_in(c, lab):
    """What the person does: Connect in BioAnalyst, Allow in BioManager; the browser comes back to BioAnalyst."""
    r = c.post("/api/biomanager/oauth/start", json={"url": lab.url})
    assert r.status_code == 200, r.text
    opener = urllib.request.build_opener(NoRedirect)
    try:
        opener.open(r.json()["authorize_url"])
        raise AssertionError("BioManager should send the browser back")
    except urllib.error.HTTPError as e:
        back = e.headers["Location"]
    p = urllib.parse.urlsplit(back)
    assert p.path == "/api/biomanager/oauth/callback"
    return c.get(p.path + "?" + p.query)


def test_signing_in_connects_without_a_pasted_token(tmp_path, lab):
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()), base_url="http://127.0.0.1:8765")
    page = sign_in(c, lab)
    assert page.status_code == 200 and "Connected to BioManager as Alex Rivera" in page.text
    assert "script" not in page.text and "default-src 'none'" in page.headers["content-security-policy"]
    assert lab.registered["redirect_uris"] == ["http://127.0.0.1:8765/api/biomanager/oauth/callback"]
    assert lab.registered["token_endpoint_auth_method"] == "none"
    conn = c.get("/api/biomanager").json()
    assert conn["connected"] and conn["signed_in"] and conn["user"]["username"] == "alex" and conn["scope"] == "propose"
    assert "refresh" not in json.dumps(conn) and "bmr_" not in json.dumps(conn)       # the page never sees it
    f = home / "biomanager.json"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert json.loads(f.read_text())["oauth"]["refresh_token"].startswith("bmr_")
    assert c.get("/api/biomanager/experiments").status_code == 200
    again = c.get(str(page.url))
    assert again.status_code == 400                                                    # a sign-in is used once


def test_a_sign_in_this_server_did_not_start_or_said_no_keeps_nothing(tmp_path, lab):
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()), base_url="http://127.0.0.1:8765")
    r = c.get("/api/biomanager/oauth/callback", params={"state": "made-up", "code": "x"})
    assert r.status_code == 400 and "not one BioAnalyst started" in r.text
    lab.deny = True
    r = sign_in(c, lab)
    assert r.status_code == 400 and "You said no" in r.text
    assert not (home / "biomanager.json").exists()


def test_the_answer_must_come_from_the_server_asked(tmp_path, lab):
    home = tmp_path / "home"
    start = OA.start(lab.url, "http://127.0.0.1:1/api/biomanager/oauth/callback")
    with pytest.raises(B.BioManagerError, match="another server"):
        OA.finish(home, start["state"], "code", iss="http://evil.example")
    assert not (home / "biomanager.json").exists()


def test_only_a_loopback_address_and_only_bioManagers_own_endpoints(lab):
    with pytest.raises(B.BioManagerError, match="127.0.0.1"):
        OA.start(lab.url, "http://192.168.1.5:8765/api/biomanager/oauth/callback")
    other = FakeLab(foreign_token_endpoint=True)
    try:
        with pytest.raises(B.BioManagerError, match="another address"):
            OA.start(other.url, "http://127.0.0.1:1/cb")
    finally:
        other.close()


def test_the_hour_long_token_is_renewed_and_an_ended_connection_says_so(tmp_path, lab):
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()), base_url="http://127.0.0.1:8765")
    sign_in(c, lab)
    d = json.loads((home / "biomanager.json").read_text())
    first = d["token"]
    d["oauth"]["expires_at"] = time.time() + 10           # nearly out: renewed before the call
    (home / "biomanager.json").write_text(json.dumps(d))
    B.Client.from_home(home).experiments()
    assert lab.refreshes == 1 and json.loads((home / "biomanager.json").read_text())["token"] != first
    # BioManager says 401 although the token looked good (its clock, a restart): renewed once, the call goes through
    d = json.loads((home / "biomanager.json").read_text())
    lab.access[d["token"]] = 0
    assert B.Client.from_home(home).experiments() == [] and lab.refreshes == 2
    # revoked in BioManager: one clear message, the person connects again
    lab.revoked = True
    d = json.loads((home / "biomanager.json").read_text())
    lab.access[d["token"]] = 0
    with pytest.raises(B.BioManagerError, match="ended this connection"):
        B.Client.from_home(home).experiments()


def test_two_requests_at_once_renew_once(tmp_path, lab):
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()), base_url="http://127.0.0.1:8765")
    sign_in(c, lab)
    d = json.loads((home / "biomanager.json").read_text())
    d["oauth"]["expires_at"] = time.time()
    (home / "biomanager.json").write_text(json.dumps(d))
    errors = []

    def call():
        try:
            B.Client.from_home(home).experiments()
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=call) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == [] and lab.refreshes == 1
