"""Module 1: read-only library, progress, and ownership tools."""
from __future__ import annotations

from . import store

_READ = {"description": "", "schema": {"type": "object", "properties": {}}}


def _schema(description: str, props: dict | None = None, required: list | None = None) -> dict:
    schema: dict = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"description": description, "schema": schema}


def _brief(b: dict) -> dict:
    return {k: b.get(k) for k in (
        "id", "title", "author", "narrator", "series", "series_id", "sequence", "asin", "state",
        "progress", "finished", "runtime_min", "lang")}


def server_info(args: dict, user: dict) -> dict:
    from abw import config
    from . import EXT_VERSION, OPERATING_MODE
    libs = {lang: lib for lang, lib in config.ABS_LIBRARIES.items() if lib}
    return {
        "extension": EXT_VERSION,
        "mode": OPERATING_MODE,
        "user_id": user.get("id"),
        "role": user.get("role"),
        "linked": bool(store.abs_user_id(user)),
        "linked_name": user.get("abs_name"),
        "libraries": libs,
    }


def search_library(args: dict, user: dict) -> dict:
    hits = store.search_books(user["id"], args)
    return {"count": len(hits), "books": [_brief(b) for b in hits]}


def get_item(args: dict, user: dict) -> dict:
    try:
        book_id = int(args["book_id"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("book_id is required") from None
    return store.book_by_id(user["id"], book_id)


def series_detail(args: dict, user: dict) -> dict:
    try:
        sid = int(args["series_id"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("series_id is required") from None
    graph = store.series_graph(user["id"])
    s = graph.get(sid)
    if not s:
        raise LookupError("series not found")
    editions = []
    for e in s["editions"]:
        books = []
        for b, state in zip(e["_books"], e["_states"]):
            prog = e["_prog"].get(b["id"], (None, False))
            books.append({"id": b["id"], "title": b["title"], "sequence": b["sequence"], "asin": b["asin"],
                          "state": state, "progress": prog[0], "finished": bool(prog[1]), "runtime_min": b["runtime_min"]})
        editions.append({"id": e["id"], "name": e["name"], "lang": e["lang"], "audible_asin": e["audible_asin"],
                         "monitored": e["monitored"], "missing": e["missing"], "upcoming": e["upcoming"],
                         "owned": e["owned"], "flags": e["flags"], "books": books})
    return {"id": s["id"], "name": s["name"], "author": s.get("author"), "missing": s["missing"],
            "owned": s["owned"], "listened": s["listened"], "editions": editions}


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


def my_progress(args: dict, user: dict) -> dict:
    which = args.get("status") or "all"
    if which not in ("finished", "in_progress", "all"):
        raise ValueError("status must be finished, in_progress, or all")
    books = {b["id"]: b for b in store.visible_books(user["id"])}
    out = []
    for row in store.progress_rows(user["id"]):
        b = books.get(row["book_id"])
        if not b:
            continue
        finished = bool(row["finished"])
        if which == "finished" and not finished:
            continue
        if which == "in_progress" and (finished or not row["progress"]):
            continue
        out.append({**_brief(b), "progress": row["progress"], "finished": finished, "updated": row["updated"]})
    return {"status": which, "count": len(out), "books": out[:100]}


def my_sessions(args: dict, user: dict) -> dict:
    limit = store._cap(args.get("limit"), 20, 50)
    offset = max(int(args.get("offset") or 0), 0)
    return store.sessions(user, limit, offset)


def my_stats(args: dict, user: dict) -> dict:
    return store.listening_hours(user)


def reading_queue(args: dict, user: dict) -> dict:
    return store.reading_queue(user["id"])


def my_ratings(args: dict, user: dict) -> dict:
    from abw import ratings
    mine = []
    for r in ratings.mine(user["id"])[:40]:
        mine.append({"book_id": r["id"], "title": r["title"], "series": r.get("series"), "stars": r.get("stars")})
    open_books = []
    for g in ratings.open_list(user["id"])[:20]:
        for b in g["books"][:10]:
            open_books.append({"book_id": b["id"], "title": b["title"], "series": g.get("series")})
    return {"ratings": mine, "unrated_finished": open_books}


def check_owned(args: dict, user: dict) -> dict:
    queries = args.get("queries") or []
    if not isinstance(queries, list) or not queries:
        raise ValueError("queries must be a list of title and author")
    if len(queries) > 20:
        raise ValueError("at most 20 queries")
    books = store.visible_books(user["id"])
    out = []
    for q in queries:
        if not isinstance(q, dict) or not (q.get("title") or "").strip():
            raise ValueError("each query needs a title")
        out.append(store.owned_match(q.get("title") or "", q.get("author"), books))
    return {"results": out}


def register(register_tool) -> None:
    specs = {
        "server_info": (_schema("Version der Erweiterung, deine Rolle, ob ein Konto verknüpft ist, und die eingerichteten Bibliotheken."), server_info),
        "search_library": (_schema("Sichtbare Bücher nach Titel, Autor, Serie oder Sprecher suchen. Höchstens 30.",
                                   {"title": {"type": "string"}, "author": {"type": "string"}, "series": {"type": "string"},
                                    "narrator": {"type": "string"}, "limit": {"type": "integer"}}), search_library),
        "get_item": (_schema("Ein sichtbares Buch samt Hörfortschritt dieses Benutzers.", {"book_id": {"type": "integer"}}, ["book_id"]), get_item),
        "series_detail": (_schema("Eine Serie: Fassungen, Zustand der Bände und der Hörfortschritt dieses Benutzers.", {"series_id": {"type": "integer"}}, ["series_id"]), series_detail),
        "list_series": (_schema("Serien seitenweise, optional nach Name oder Autor.",
                                {"query": {"type": "string"}, "limit": {"type": "integer"}, "offset": {"type": "integer"}}), list_series),
        "my_progress": (_schema("Hörfortschritt nur dieses Benutzers. status: finished, in_progress oder all.",
                               {"status": {"type": "string"}}), my_progress),
        "my_sessions": (_schema("Hörsitzungen des verknüpften Kontos. Leer, wenn kein Konto verknüpft ist.",
                               {"limit": {"type": "integer"}, "offset": {"type": "integer"}}), my_sessions),
        "my_stats": (_schema("Hörstunden des verknüpften Kontos über 7, 30 und 365 Tage sowie insgesamt."), my_stats),
        "reading_queue": (_schema("Die Leseliste dieses Benutzers und der jeweils nächste Band."), reading_queue),
        "my_ratings": (_schema("Sterne dieses Benutzers und fertig gehörte Bücher ohne Bewertung."), my_ratings),
        "check_owned": (_schema("Ob Titel in der Bibliothek sind. Trifft einen Buchtitel oder einen Seriennamen. Höchstens 20.",
                               {"queries": {"type": "array"}}), check_owned),
    }
    for name, (spec, handler) in specs.items():
        register_tool(name, spec, handler)
