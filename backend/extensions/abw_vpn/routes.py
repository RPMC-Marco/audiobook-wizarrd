"""Administrator HTTP API for the optional VPN module."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import client, config

router = APIRouter(prefix="/api/vpn", tags=["vpn"])


class LocationBody(BaseModel):
    country: str | None = None
    city: str | None = None
    server: str | None = Field(None, description="auto or a server id from GET /servers")


def _require_enabled() -> None:
    if not config.enabled():
        raise HTTPException(404, "VPN-Modul ist nicht eingeschaltet.")


def _unavailable() -> dict[str, Any]:
    return {
        "enabled": True,
        "available": False,
        "busy": False,
        "connection": "unavailable",
        "health": "unknown",
        "provider": None,
        "protocol": None,
        "kill_switch": False,
        "routing_mode": None,
        "apps": [],
        "public_ip": None,
        "connected": None,
        "preference": None,
        "servers": [],
        "locations": [],
        "updated_at": None,
        "error": "VPN-Steuerung nicht erreichbar oder nicht eingerichtet.",
        "warnings": ["VPN-Schutz steht gerade nicht zur Verfügung."],
    }


def _shape(raw: dict[str, Any]) -> dict[str, Any]:
    connected = raw.get("connected") if isinstance(raw.get("connected"), dict) else None
    preference = raw.get("preference") if isinstance(raw.get("preference"), dict) else None
    servers = raw.get("servers") if isinstance(raw.get("servers"), list) else []
    apps = raw.get("apps") if isinstance(raw.get("apps"), list) else []
    warnings = raw.get("warnings") if isinstance(raw.get("warnings"), list) else []
    connection = raw.get("connection") or "unavailable"
    return {
        "enabled": True,
        "available": bool(raw.get("available", True)),
        "busy": bool(raw.get("busy")),
        "connection": connection,
        "health": raw.get("health") or "unknown",
        "provider": raw.get("provider"),
        "protocol": raw.get("protocol"),
        "kill_switch": bool(raw.get("kill_switch")),
        "routing_mode": raw.get("routing_mode"),
        "apps": [str(a) for a in apps][:20],
        "public_ip": raw.get("public_ip"),
        "connected": _place(connected),
        "preference": _place(preference),
        "servers": [_server(s) for s in servers if isinstance(s, dict)][:80],
        "locations": [_location(s) for s in (raw.get("locations") if isinstance(raw.get("locations"), list) else []) if isinstance(s, dict)][:400],
        "updated_at": raw.get("updated_at"),
        "error": raw.get("error"),
        "warnings": [str(w)[:400] for w in warnings][:12],
    }


def _place(value: dict | None) -> dict | None:
    if not value:
        return None
    out = {}
    for key in ("country", "city", "region", "server", "hostname", "mode"):
        if value.get(key) not in (None, ""):
            out[key] = str(value[key])[:120]
    return out or None


def _server(value: dict) -> dict:
    return {
        "id": str(value.get("id") or value.get("server") or "")[:80],
        "label": str(value.get("label") or value.get("id") or "")[:120],
        "selected": bool(value.get("selected")),
        "country": str(value["country"])[:80] if value.get("country") else None,
        "city": str(value["city"])[:80] if value.get("city") else None,
        "hostname": str(value["hostname"])[:120] if value.get("hostname") else None,
    }


def _location(value: dict) -> dict:
    return {
        "country": str(value.get("country") or "")[:80],
        "city": str(value.get("city") or "")[:80],
    }


def _call(method: str, path: str, body: dict | None = None, timeout: float = 20) -> dict:
    _require_enabled()
    if not config.configured():
        if method == "GET" and path == "/status":
            return _unavailable()
        raise HTTPException(503, "VPN-Steuerung ist nicht eingerichtet.")
    try:
        return client.request(method, path, body, timeout=timeout)
    except client.ControllerError as exc:
        if method == "GET" and path == "/status":
            data = _unavailable()
            data["error"] = str(exc)
            return data
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/status")
def vpn_status():
    _require_enabled()
    return _shape(_call("GET", "/status"))


@router.post("/on")
def vpn_on():
    return _shape(_call("POST", "/on", {}, timeout=180))


@router.post("/off")
def vpn_off():
    return _shape(_call("POST", "/off", {}, timeout=180))


@router.post("/reconnect")
def vpn_reconnect():
    return _shape(_call("POST", "/reconnect", {}, timeout=180))


@router.get("/servers")
def vpn_servers(country: str | None = None, city: str | None = None):
    _require_enabled()
    path = "/servers"
    query = []
    if country:
        query.append("country=" + quote(country, safe=""))
    if city:
        query.append("city=" + quote(city, safe=""))
    if query:
        path += "?" + "&".join(query)
    raw = _call("GET", path, timeout=45)
    shaped = _shape(raw)
    return {"servers": shaped["servers"], "locations": shaped["locations"],
            "preference": shaped["preference"], "connected": shaped["connected"],
            "limitation": raw.get("limitation")}


@router.post("/location")
def vpn_location(body: LocationBody):
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if not payload:
        raise HTTPException(400, "Keine Ortsangabe.")
    return _shape(_call("POST", "/location", payload, timeout=180))
