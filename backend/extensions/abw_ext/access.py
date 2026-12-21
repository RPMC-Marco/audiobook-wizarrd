"""Remaining library listing that upstream MCP does not yet provide."""
from __future__ import annotations

from . import store


def _schema(description: str, props: dict | None = None, required: list | None = None) -> dict:
    schema: dict = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"description": description, "schema": schema}


def list_series(args: dict, user: dict) -> dict:
    from abw import db
    q = db.norm(args.get("query") or "")
    limit = store._cap(args.get("limit"), 30, 100)
    offset = max(int(args.get("offset") or 0), 0)
    rows = []
    for s in store.series_graph(user["id"]).values():
        if q and q not in db.norm(s["name"]) and q not in db.norm(s.get("author") or ""):
            continue
        rows.append({"id": s["id"], "name": s["name"], "author": s.get("author"), "owned": s["owned"],
                     "missing": s["missing"], "upcoming": sum(e["upcoming"] for e in s["editions"]),
                     "listened": s["listened"]})
    rows.sort(key=lambda r: (r["name"] or "").casefold())
    page = rows[offset:offset + limit]
    return {"total": len(rows), "offset": offset, "series": page}


def register(register_tool) -> None:
    register_tool("list_series", _schema("Serien seitenweise, optional nach Name oder Autor.",
                                        {"query": {"type": "string"}, "limit": {"type": "integer"}, "offset": {"type": "integer"}}),
                  list_series)
