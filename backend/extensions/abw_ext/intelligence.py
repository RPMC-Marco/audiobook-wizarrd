"""Catalogue coverage preview. Listening intelligence now lives in upstream mcp_read."""
from __future__ import annotations

from . import store


def catalogue_status(args: dict, user: dict) -> dict:
    try:
        sid = int(args["series_id"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("series_id is required") from None
    graph = store.series_graph(user["id"])
    s = graph.get(sid)
    if not s:
        raise LookupError("series not found")
    edition = max(s["editions"], key=lambda e: e["owned"])
    if not edition["audible_asin"]:
        status = "unmatched"
    elif edition["missing"]:
        status = "gap"
    elif edition["upcoming"]:
        status = "upcoming"
    else:
        status = "caught_up"
    return {"series_id": sid, "name": s["name"], "catalogue_status": status, "audible_asin": edition["audible_asin"],
            "missing": edition["missing"], "upcoming": edition["upcoming"],
            "note": "Catalogue coverage only. This does not say the story is finished."}


def register(register_tool) -> None:
    register_tool("catalogue_status", {
        "description": "Katalogstand einer Serie: unmatched, caught_up, gap oder upcoming.",
        "schema": {"type": "object", "properties": {"series_id": {"type": "integer"}}, "required": ["series_id"]},
    }, catalogue_status)
