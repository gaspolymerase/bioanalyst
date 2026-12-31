"""The analysis server on another machine (web_remote.py, cli.py --uds): files uploaded to it, the machine's name
recorded, and a server that listens on a Unix socket only its owner can reach and leaves when its SSH connection
closes."""

import json
import os
import socket
import stat
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from benchanalyst.web_remote import safe_rel
from conftest import ScriptedClient

TOKEN = "t0k3n"


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "home", AgentConfig(), client_factory=lambda: ScriptedClient([]), token=TOKEN)
    return TestClient(app), tmp_path / "home"


def test_files_are_uploaded_into_a_folder_of_their_own(client):
    c, home = client
    h = {"x-benchanalyst-token": TOKEN}
    assert c.post("/api/uploads").status_code == 403                  # a change needs the app's token
    up = c.post("/api/uploads", headers=h).json()
    assert up["path"] == str(home / "uploads" / up["id"])
    r = c.put(f"/api/uploads/{up['id']}", params={"rel": "plate 1/raw.csv"}, content=b"Well,OD\nA1,0.1\n", headers=h)
    assert r.status_code == 200 and r.json()["size"] == 15
    assert (home / "uploads" / up["id"] / "plate 1" / "raw.csv").read_bytes() == b"Well,OD\nA1,0.1\n"
    for bad in ("../x.csv", "/etc/passwd", "a/../../x", ".hidden", "a/.git/config", ""):
        assert c.put(f"/api/uploads/{up['id']}", params={"rel": bad}, content=b"x", headers=h).status_code == 400, bad
    assert c.put("/api/uploads/000000000000", params={"rel": "a.csv"}, content=b"x", headers=h).status_code == 404
    assert c.put("/api/uploads/..", params={"rel": "a.csv"}, content=b"x", headers=h).status_code == 404
    assert not list((home / "uploads" / up["id"]).rglob(".*.part"))   # no half-written file left behind


def test_a_name_must_stay_inside_the_upload():
    assert str(safe_rel("plate 1/raw.csv")) == "plate 1/raw.csv"
    for bad in ("a/../b", "/abs", "C:/x", ".hidden", ""):
        with pytest.raises(ValueError):
            safe_rel(bad)


def test_the_machine_is_recorded(client):
    c, _ = client
    assert c.get("/api/health").json()["host"] == socket.gethostname()


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no Unix sockets here")
def test_a_server_on_a_unix_socket_only_its_owner_reaches(tmp_path):
    sock = tmp_path / "run" / "web.sock"
    env = {**os.environ, "BENCHANALYST_WEB_TOKEN": TOKEN}
    p = subprocess.Popen([sys.executable, "-m", "benchanalyst.cli", "web", "--uds", str(sock), "--home",
                          str(tmp_path / "home"), "--base-url", "http://127.0.0.1:31999/v1"],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(300):
            if sock.exists():
                break
            time.sleep(0.1)
        assert sock.exists(), p.stdout.read1().decode() if p.poll() is not None else "no socket"
        assert stat.S_IMODE(sock.parent.stat().st_mode) == 0o700
        body = b""
        for _ in range(50):
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(str(sock))
                s.sendall(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:5000\r\nConnection: close\r\n\r\n")
                while chunk := s.recv(65536):
                    body += chunk
                s.close()
                break
            except OSError:
                time.sleep(0.1)
        head, _, payload = body.partition(b"\r\n\r\n")
        assert head.startswith(b"HTTP/1.1 200"), body[:200]
        assert json.loads(payload)["app"] == "benchanalyst"
    finally:
        p.terminate()
        p.wait(timeout=20)
    assert not sock.exists()                                          # removed when the server stops


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no Unix sockets here")
def test_the_server_leaves_when_its_ssh_connection_closes(tmp_path):
    # without a terminal, sshd sends no hangup when the app's connection drops: the closed stdin is the signal
    sock = tmp_path / "run" / "web.sock"
    p = subprocess.Popen([sys.executable, "-m", "benchanalyst.cli", "web", "--uds", str(sock), "--exit-on-eof",
                          "--home", str(tmp_path / "home"), "--base-url", "http://127.0.0.1:31999/v1"],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        if sock.exists():
            break
        time.sleep(0.1)
    assert sock.exists() and p.poll() is None
    p.stdin.close()
    assert p.wait(timeout=20) == 0
    assert not sock.exists()
