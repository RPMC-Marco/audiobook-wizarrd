#!/usr/bin/env python3
"""Narrow host API for ABW. Python 3: status/on/off/reconnect/servers/location only."""
from __future__ import annotations

import hmac
import json
import os
import stat
import subprocess
import sys
import time
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, UnixStreamServer

VPN_DIR = os.environ.get("VPN_DIR") or os.path.dirname(os.path.abspath(__file__))
CTL = os.environ.get("VPN_CTL") or os.path.join(VPN_DIR, "vpn-ctl.sh")
RUN = os.path.join(VPN_DIR, "run")
SOCK = os.environ.get("VPN_SOCK") or os.path.join(RUN, "vpn.sock")
TOKEN_FILE = os.environ.get("VPN_TOKEN_FILE") or os.path.join(RUN, "control.token")


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def token() -> str:
    try:
        with open(TOKEN_FILE, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def authorized(handler: BaseHTTPRequestHandler) -> bool:
    got = handler.headers.get("Authorization") or handler.headers.get("authorization") or ""
    expect = token()
    if not expect or not got.lower().startswith("bearer "):
        return False
    return hmac.compare_digest(got[7:].strip(), expect)


def run_ctl(args: list[str], timeout: int = 180) -> tuple[int, str]:
    cmd = ["sh", CTL, *args]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=VPN_DIR,
            timeout=timeout,
            check=False,
        )
        text = proc.stdout.decode("utf-8", "replace") if proc.stdout else ""
        return proc.returncode, text
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    except OSError as exc:
        return 1, str(exc)


def kv_lines(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if "=" not in line:
            continue
        if line.startswith((
            "gluetun_publicip_json=", "limitation=", "preference_country=",
            "preference_city=", "query_country=", "query_city=", "location=",
        )):
            key, val = line.split("=", 1)
            data[key] = val
            continue
        for part in line.split():
            if "=" not in part:
                continue
            key, val = part.split("=", 1)
            if key and key not in data:
                data[key] = val
    return data


def parse_geo(raw: str) -> dict[str, str]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, str] = {}
    mapping = (("country", "country"), ("city", "city"), ("region", "region"),
               ("public_ip", "public_ip"), ("ip", "public_ip"))
    for src, dst in mapping:
        if data.get(src):
            out[dst] = str(data[src])
    return out


def status_payload(text: str, code: int) -> dict:
    kv = kv_lines(text)
    geo = parse_geo(kv.get("gluetun_publicip_json", ""))
    connection = kv.get("connection") or "unavailable"
    health = kv.get("media_vpn_health") or "unknown"
    vpn_ip = kv.get("public_ip_vpn")
    if vpn_ip in (None, "", "unknown"):
        vpn_ip = geo.get("public_ip")
    if vpn_ip == "unknown":
        vpn_ip = None
    connected = None
    if connection == "connected":
        connected = {
            "country": geo.get("country") or kv.get("preference_country") or "Canada",
            "city": geo.get("city") or kv.get("preference_city") or "Toronto",
            "server": kv.get("endpoint_ip") or None,
        }
    apps = [a.strip() for a in (kv.get("apps") or "Jackett").split(",") if a.strip()]
    warnings = []
    if connection == "error":
        warnings.append("VPN mode is selected but the tunnel is not healthy. Kill-switch should block WAN.")
    if "LOCKED" in text:
        warnings.append("Another VPN action is already running.")
    err = None
    if code != 0:
        lines = [ln for ln in text.strip().splitlines() if ln]
        err = (lines[-1] if lines else "VPN controller error")[:400]
    return {
        "available": True,
        "busy": False,
        "desired_mode": kv.get("desired_mode"),
        "connection": connection if code == 0 or connection else "error",
        "health": health,
        "provider": kv.get("provider") or "expressvpn",
        "protocol": kv.get("protocol") or "openvpn",
        "kill_switch": kv.get("kill_switch") == "yes",
        "routing_mode": kv.get("routing_mode") or "direct",
        "apps": apps,
        "public_ip": vpn_ip,
        "connected": connected,
        "preference": {
            "country": kv.get("preference_country") or "Canada",
            "city": kv.get("preference_city") or "Toronto",
            "server": kv.get("preference_server") or "auto",
        },
        "updated_at": utc_now(),
        "error": err,
        "warnings": warnings,
    }


def servers_payload(text: str) -> dict:
    kv = kv_lines(text)
    servers = []
    locations = []
    seen = set()
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("location="):
            raw = line[len("location="):]
            if "|" not in raw:
                continue
            country, city = raw.split("|", 1)
            key = (country, city)
            if key not in seen:
                seen.add(key)
                locations.append({"country": country, "city": city})
            continue
        if not line.startswith("server="):
            continue
        selected = False
        country = kv.get("query_country") or kv.get("preference_country") or "Canada"
        city = kv.get("query_city") or kv.get("preference_city") or "Toronto"
        hostname = None
        if "|" in line:
            parts = line.split("|")
            ident = parts[0][len("server="):]
            fields = parts[1:]
        else:
            parts = line.split()
            ident = parts[0][len("server="):]
            fields = parts[1:]
        for part in fields:
            if part.startswith("selected="):
                selected = part.split("=", 1)[1] == "yes"
            elif part.startswith("country="):
                country = part.split("=", 1)[1]
            elif part.startswith("city="):
                city = part.split("=", 1)[1]
            elif part.startswith("hostname="):
                hostname = part.split("=", 1)[1]
        label = "Automatic in this location" if ident == "auto" else ident
        servers.append({
            "id": ident,
            "label": label,
            "selected": selected,
            "country": country,
            "city": city,
            "hostname": hostname,
        })
    return {
        "servers": servers,
        "locations": locations,
        "preference": {
            "country": kv.get("preference_country") or "Canada",
            "city": kv.get("preference_city") or "Toronto",
            "server": kv.get("preference_server") or "auto",
        },
        "limitation": kv.get("limitation") or "Locations come from the provider catalog.",
        "available": True,
        "updated_at": utc_now(),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (utc_now(), fmt % args))
        sys.stderr.flush()

    def _json(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def handle_one(self) -> None:
        if not authorized(self):
            self._json(401, {"error": "unauthorized"})
            return
        path = self.path.split("?", 1)[0]
        if self.command == "GET" and path == "/status":
            code, text = run_ctl(["status"], timeout=45)
            if code == 9:
                self._json(409, {"error": "Eine andere VPN-Aktion laeuft noch.", "busy": True})
                return
            self._json(200, status_payload(text, code))
            return
        if self.command == "GET" and path == "/servers":
            query = ""
            if "?" in self.path:
                query = self.path.split("?", 1)[1]
            country = ""
            city = ""
            for part in query.split("&"):
                if part.startswith("country="):
                    country = unquote(part.split("=", 1)[1])
                elif part.startswith("city="):
                    city = unquote(part.split("=", 1)[1])
            args = ["servers"]
            if country:
                args.append(country)
            if city:
                args.append(city)
            code, text = run_ctl(args, timeout=45)
            if code != 0:
                self._json(502, {"error": (text or "")[-400:]})
                return
            self._json(200, servers_payload(text))
            return
        if self.command == "POST" and path in ("/on", "/off", "/reconnect"):
            code, text = run_ctl([path.lstrip("/")], timeout=180)
            if code == 9:
                self._json(409, {"error": "Eine andere VPN-Aktion laeuft noch.", "busy": True})
                return
            if code == 4:
                self._json(400, {"error": "Neu verbinden nur im VPN-Modus.", "busy": False})
                return
            self._json(200 if code == 0 else 502, status_payload(text, code))
            return
        if self.command == "POST" and path == "/location":
            data = self._read_json()
            country = str(data.get("country") or "")
            city = str(data.get("city") or "")
            server = str(data.get("server") or "")
            code, text = run_ctl(["location", country, city, server], timeout=180)
            if code == 9:
                self._json(409, {"error": "Eine andere VPN-Aktion laeuft noch.", "busy": True})
                return
            if code == 5:
                self._json(400, {"error": "Dieser Ort steht nicht im Anbieterkatalog.", "busy": False})
                return
            self._json(200 if code == 0 else 502, status_payload(text, code))
            return
        self._json(404, {"error": "unknown"})

    def do_GET(self) -> None:
        self.handle_one()

    def do_POST(self) -> None:
        self.handle_one()


class Server(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    if not os.path.isdir(RUN):
        os.makedirs(RUN)
        os.chmod(RUN, 0o750)
    if not os.path.isfile(TOKEN_FILE) or os.path.getsize(TOKEN_FILE) < 8:
        sys.stderr.write("missing control.token\n")
        return 2
    if os.path.exists(SOCK):
        os.unlink(SOCK)
    server = Server(SOCK, Handler)
    os.chmod(SOCK, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IWGRP | stat.S_IROTH | stat.S_IWOTH)
    sys.stderr.write("vpn-bridge python=%s listening on %s\n" % (sys.version.split()[0], SOCK))
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if os.path.exists(SOCK):
            os.unlink(SOCK)
    return 0


if __name__ == "__main__":
    sys.exit(main())
