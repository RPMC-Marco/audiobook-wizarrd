"""Narrow HTTP client for the host VPN controller (URL or Unix socket)."""
from __future__ import annotations

import http.client
import json
import socket
from typing import Any
from urllib.parse import urlparse

from . import config

ALLOWED = {
    "ok", "busy", "available", "desired_mode", "connection", "health", "provider",
    "protocol", "kill_switch", "routing_mode", "apps", "public_ip", "connected",
    "preference", "servers", "locations", "updated_at", "error", "warnings", "location_apply",
    "result", "limitation",
}
SECRET_FRAGMENTS = ("pass", "user", "token", "secret", "credential", "auth", "key")


class ControllerError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class UnixHTTPSConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._unix = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._unix)
        self.sock = sock


def _headers() -> dict[str, str]:
    token = config.token()
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _conn(timeout: float) -> http.client.HTTPConnection:
    url = config.control_url()
    sock = config.control_socket()
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ControllerError("VPN-Steuerung: unbekannte Adresse.")
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if parsed.scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout)
        return http.client.HTTPConnection(host, port, timeout=timeout)
    if sock:
        return UnixHTTPSConnection(sock, timeout)
    raise ControllerError("VPN-Steuerung ist nicht eingerichtet.", 503)


def _path(url_path: str) -> str:
    url = config.control_url()
    if not url:
        return url_path
    parsed = urlparse(url)
    base = parsed.path.rstrip("/")
    if not base or base == "/":
        return url_path
    return base + url_path


NESTED_KEYS = {
    "country", "city", "region", "server", "hostname", "mode", "id", "label", "selected",
}


def _scrub(value: Any, nested: bool = False) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            low = str(key).lower()
            if any(part in low for part in SECRET_FRAGMENTS):
                continue
            allow = NESTED_KEYS if nested else ALLOWED
            if key not in allow and not isinstance(item, (dict, list)):
                continue
            child_nested = nested or key in {"connected", "preference", "servers", "locations"}
            out[key] = _scrub(item, nested=child_nested)
        return out
    if isinstance(value, list):
        return [_scrub(item, nested=nested) for item in value]
    if isinstance(value, str) and len(value) > 400:
        return value[:400]
    return value


def request(method: str, path: str, body: dict | None = None, timeout: float = 20) -> dict:
    if not config.configured():
        raise ControllerError("VPN-Steuerung ist nicht eingerichtet.", 503)
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    conn = _conn(timeout)
    try:
        conn.request(method, _path(path), body=payload, headers=_headers())
        resp = conn.getresponse()
        raw = resp.read()
    except OSError as exc:
        raise ControllerError("VPN-Steuerung nicht erreichbar.", 503) from exc
    finally:
        conn.close()
    if resp.status == 401:
        raise ControllerError("VPN-Steuerung: Anmeldung fehlgeschlagen.", 502)
    if resp.status == 409:
        raise ControllerError("Eine andere VPN-Aktion läuft noch.", 409)
    if resp.status == 404:
        raise ControllerError("Die VPN-Steuerung kennt diese Aktion nicht.", 404)
    text = raw.decode("utf-8", errors="replace") if raw else ""
    try:
        data = json.loads(text) if text else {}
    except json.JSONDecodeError as exc:
        raise ControllerError("VPN-Steuerung antwortet nicht mit gültigen Daten.", 502) from exc
    if not isinstance(data, dict):
        raise ControllerError("VPN-Steuerung antwortet nicht mit gültigen Daten.", 502)
    if resp.status >= 400:
        msg = data.get("error") or data.get("detail") or "VPN-Steuerung hat die Aktion abgelehnt."
        raise ControllerError(str(msg)[:400], 502 if resp.status >= 500 else resp.status)
    return _scrub(data)
