"""Optional VPN module: off by default, admin-only, no secrets in responses."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from abw import auth, db
from abw.api import app
from abw_vpn import attach
from abw_vpn.client import _scrub

attach(app)


@pytest.fixture
def client():
    db.init()
    return TestClient(app)


def test_disabled_is_hidden(client, monkeypatch):
    monkeypatch.delenv("ABW_VPN", raising=False)
    assert client.get("/api/vpn/status").status_code == 404
    assert client.get("/api/auth/state").json().get("vpn") is False


class _Handler(BaseHTTPRequestHandler):
    store = {
        "connection": "connected",
        "health": "healthy",
        "provider": "expressvpn",
        "protocol": "openvpn",
        "kill_switch": True,
        "routing_mode": "vpn",
        "apps": ["Indexer"],
        "public_ip": "203.0.113.10",
        "connected": {"country": "Canada", "city": "Toronto", "server": "203.0.113.20"},
        "preference": {"country": "Canada", "city": "Toronto", "server": "auto"},
        "servers": [{"id": "auto", "label": "Automatic", "selected": True, "country": "Canada", "city": "Toronto"}],
        "locations": [
            {"country": "Canada", "city": "Montreal"},
            {"country": "Canada", "city": "Toronto"},
            {"country": "United States", "city": "New York"},
        ],
        "updated_at": "2026-12-21T00:00:00+00:00",
        "error": None,
        "warnings": [],
        "password": "should-never-appear",
        "OPENVPN_USER": "secret-user",
        "available": True,
        "busy": False,
    }
    last = None
    token = "test-token"

    def log_message(self, format, *args):  # noqa: A003
        return

    def _read(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _send(self, code, body):
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != f"Bearer {self.token}":
            self._send(401, {"error": "no"})
            return
        if self.path == "/status":
            self._send(200, self.store)
            return
        if self.path == "/servers" or self.path.startswith("/servers?"):
            self._send(200, {"servers": self.store["servers"], "locations": self.store["locations"],
                             "preference": self.store["preference"],
                             "limitation": "Locations come from the provider catalog."})
            return
        self._send(404, {"error": "missing"})

    def do_POST(self):  # noqa: N802
        if self.headers.get("Authorization") != f"Bearer {self.token}":
            self._send(401, {"error": "no"})
            return
        _Handler.last = (self.path, json.loads(self._read() or b"{}"))
        if self.path == "/off":
            body = {**self.store, "connection": "disconnected", "routing_mode": "direct",
                    "kill_switch": False, "public_ip": None, "connected": None}
            self._send(200, body)
            return
        if self.path in ("/on", "/reconnect", "/location"):
            self._send(200, self.store)
            return
        self._send(404, {"error": "missing"})


@pytest.fixture
def control(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    monkeypatch.setenv("ABW_VPN", "1")
    monkeypatch.setenv("ABW_VPN_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("ABW_VPN_TOKEN", "test-token")
    yield server
    server.shutdown()


def test_status_and_controls(client, control):
    assert client.get("/api/auth/state").json()["vpn"] is True
    got = client.get("/api/vpn/status").json()
    assert got["connection"] == "connected"
    assert got["public_ip"] == "203.0.113.10"
    assert got["connected"]["city"] == "Toronto"
    assert got["preference"]["server"] == "auto"
    assert got["apps"] == ["Indexer"]
    blob = json.dumps(got)
    assert "should-never-appear" not in blob
    assert "secret-user" not in blob
    assert "password" not in blob.lower()
    on = client.post("/api/vpn/on").json()
    assert on["connection"] == "connected"
    off = client.post("/api/vpn/off").json()
    assert off["connection"] == "disconnected"
    assert off["routing_mode"] == "direct"
    rec = client.post("/api/vpn/reconnect").json()
    assert rec["kill_switch"] is True
    loc = client.post("/api/vpn/location", json={"country": "Canada", "city": "Toronto", "server": "auto"}).json()
    assert loc["preference"]["country"] == "Canada"
    assert _Handler.last[0] == "/location"
    servers = client.get("/api/vpn/servers").json()
    assert servers["servers"][0]["id"] == "auto"
    assert {"country": "Canada", "city": "Toronto"} in servers["locations"]
    filtered = client.get("/api/vpn/servers", params={"country": "United States", "city": "New York"}).json()
    assert filtered["locations"][2]["city"] == "New York"


def test_member_cannot_call_vpn(control, monkeypatch):
    db.init()
    c = db.conn()
    c.execute("DELETE FROM user")
    c.execute("DELETE FROM session")
    c.execute("INSERT INTO user(id, name, hash, role, created) VALUES(1,'Ada','x','admin','x'),(2,'Bea','x','user','x')")
    try:
        token = auth.open_session(2)
        member = TestClient(app, cookies={"abw_session": token})
        assert member.get("/api/vpn/status").status_code == 403
        assert member.get("/api/vpn/servers").status_code == 403
        assert member.post("/api/vpn/location", json={"country": "Canada", "city": "Toronto", "server": "auto"}).status_code == 403
    finally:
        c.execute("DELETE FROM user")
        c.execute("DELETE FROM session")


def test_unconfigured_status_is_unavailable(client, monkeypatch):
    monkeypatch.setenv("ABW_VPN", "1")
    monkeypatch.delenv("ABW_VPN_URL", raising=False)
    monkeypatch.delenv("ABW_VPN_SOCKET", raising=False)
    monkeypatch.delenv("ABW_VPN_TOKEN", raising=False)
    got = client.get("/api/vpn/status").json()
    assert got["connection"] == "unavailable"
    assert got["enabled"] is True
    assert client.post("/api/vpn/on").status_code == 503


def test_scrub_drops_secrets():
    clean = _scrub({"public_ip": "1.2.3.4", "password": "x", "token": "y", "connection": "connected"})
    assert clean["public_ip"] == "1.2.3.4"
    assert "password" not in clean and "token" not in clean
