"""Reads used by the extension. No inserts. Imports of the application happen inside functions so this package can load while mcp is still importing."""
from __future__ import annotations


def _db():
    from abw import db
    return db


def _api():
    from abw import api
    return api


def abs_user_id(user: dict) -> str | None:
    from abw import auth
    return auth.linked_account(user)[0]


def abs_name(user: dict) -> str | None:
    from abw import auth
    return auth.linked_account(user)[1]


def series_graph(user_id: int) -> dict:
    return _api().load(user_id)


def progress(user_id: int) -> dict:
    return _api().progress_of(user_id)


def progress_rows(user_id: int) -> list[dict]:
    rows = _db().conn().execute(
        "SELECT book_id, progress, finished, updated FROM user_progress WHERE user_id=?", (user_id,)).fetchall()
    return [dict(r) for r in rows]


def _row_book(s: dict, e: dict, b, state: str) -> dict:
    prog = e["_prog"].get(b["id"], (None, False))
    keys = set(b.keys())
    return {
        "id": b["id"], "title": b["title"], "subtitle": b["subtitle"], "author": b["author"], "narrator": b["narrator"],
        "asin": b["asin"], "sequence": b["sequence"], "seq": b["seq"], "runtime_min": b["runtime_min"],
        "audible_min": b["audible_min"] if "audible_min" in keys else None,
        "owned": bool(b["owned"]), "state": state, "progress": prog[0], "finished": bool(prog[1]),
        "series_id": s["id"], "series": e["name"], "series_author": s.get("author"), "edition_id": e["id"],
        "lang": e["lang"], "audible_asin": e["audible_asin"], "edition_missing": e["missing"],
        "edition_upcoming": e["upcoming"], "release_date": b["release_date"], "added_at": b["added_at"],
        "num_chapters": b["num_chapters"] if "num_chapters" in keys else None,
        "abs_item_id": b["abs_item_id"], "rel_path": b["rel_path"] if "rel_path" in keys else None,
    }


def visible_books(user_id: int) -> list[dict]:
    out = []
    for s in series_graph(user_id).values():
        for e in s["editions"]:
            for b, state in zip(e["_books"], e["_states"]):
                out.append(_row_book(s, e, b, state))
    return out


def book_by_id(user_id: int, book_id: int) -> dict:
    for b in visible_books(user_id):
        if b["id"] == book_id:
            return b
    raise LookupError("book not found")


def _cap(value, default: int, limit: int) -> int:
    try:
        n = int(value if value is not None else default)
    except (TypeError, ValueError):
        raise ValueError("limit must be an integer") from None
    return min(max(n, 1), limit)


def search_books(user_id: int, args: dict) -> list[dict]:
    db = _db()
    title, author = db.norm(args.get("title") or ""), db.norm(args.get("author") or "")
    series, narrator = db.norm(args.get("series") or ""), db.norm(args.get("narrator") or "")
    if not any((title, author, series, narrator)):
        raise ValueError("provide title, author, series, or narrator")
    hits = []
    for b in visible_books(user_id):
        if title and title not in db.norm(b["title"]):
            continue
        if author and author not in db.norm(b["author"] or ""):
            continue
        if series and series not in db.norm(b["series"] or ""):
            continue
        if narrator and narrator not in db.norm(b["narrator"] or ""):
            continue
        hits.append(b)
    return hits[:_cap(args.get("limit"), 30, 30)]


def owned_match(title: str, author: str | None, books: list[dict]) -> dict:
    db = _db()
    nt = db.norm(title)
    base = {"title": title, "author": author, "owned": False, "confidence": "none", "book_id": None, "series": None}
    if not nt:
        return base
    na = db.norm(author or "")

    def author_ok(b: dict) -> bool:
        if not na:
            return True
        return na in db.norm(b["author"] or "") or na in db.norm(b["series_author"] or "")

    titled = [b for b in books if b["owned"] and db.norm(b["title"]) == nt and author_ok(b)]
    if len(titled) == 1:
        b = titled[0]
        return {**base, "owned": True, "confidence": "exact", "book_id": b["id"], "series": b["series"]}
    if len(titled) > 1:
        return {**base, "owned": True, "confidence": "possible", "series": titled[0]["series"]}
    editions = [b for b in books if b["owned"] and db.norm(b["series"]) == nt and author_ok(b)]
    if editions:
        return {**base, "owned": True, "confidence": "likely", "book_id": editions[0]["id"], "series": editions[0]["series"]}
    return base


def sessions(user: dict, limit: int, offset: int) -> dict:
    linked = abs_user_id(user)
    if not linked:
        return {"linked": False, "sessions": [], "total": 0}
    c = _db().conn()
    total = c.execute("SELECT COUNT(*) FROM listen_session WHERE abs_user_id=? AND seconds>0", (linked,)).fetchone()[0]
    rows = c.execute(
        "SELECT id, username, title, author, day, started, seconds FROM listen_session WHERE abs_user_id=? AND seconds>0"
        " ORDER BY started DESC LIMIT ? OFFSET ?",
        (linked, limit, offset)).fetchall()
    return {"linked": True, "total": total, "offset": offset, "sessions": [dict(r) for r in rows]}


def listening_hours(user: dict) -> dict:
    linked = abs_user_id(user)
    if not linked:
        return {"linked": False, "hours_7": 0, "hours_30": 0, "hours_365": 0, "hours_all": 0}
    from datetime import date, timedelta
    c = _db().conn()

    def hours(since: str | None) -> float:
        if since:
            sec = c.execute("SELECT COALESCE(SUM(seconds),0) FROM listen_session WHERE abs_user_id=? AND day>=?", (linked, since)).fetchone()[0]
        else:
            sec = c.execute("SELECT COALESCE(SUM(seconds),0) FROM listen_session WHERE abs_user_id=?", (linked,)).fetchone()[0]
        return round(sec / 3600, 1)

    today = date.today()
    return {
        "linked": True,
        "hours_7": hours((today - timedelta(days=7)).isoformat()),
        "hours_30": hours((today - timedelta(days=30)).isoformat()),
        "hours_365": hours((today - timedelta(days=365)).isoformat()),
        "hours_all": hours(None),
        "scope": "user",
    }


def reading_queue(user_id: int) -> dict:
    """Queue rows only. Does not call toread.overview, which deletes finished entries."""
    from abw import toread
    db = _db()
    graph = series_graph(user_id)
    editions = {e["id"]: (s, e) for s in graph.values() for e in s["editions"]}
    books = {b["id"]: b for s in graph.values() for e in s["editions"] for b in e["_books"]}
    items = []
    for r in db.conn().execute("SELECT kind, ref_id, pos, source FROM toread WHERE user_id=? ORDER BY pos", (user_id,)):
        if r["kind"] == "edition":
            se = editions.get(r["ref_id"])
            nxt = toread.next_of(se[1]) if se else None
            if not nxt:
                continue
            b, state, left = nxt
            items.append({"pos": r["pos"], "kind": "edition", "series_id": se[0]["id"], "series": se[1]["name"],
                          "book_id": b["id"], "title": b["title"], "state": state, "left": left})
        elif r["kind"] == "book" and r["ref_id"] in books:
            b = books[r["ref_id"]]
            items.append({"pos": r["pos"], "kind": "book", "series_id": None, "series": None,
                          "book_id": b["id"], "title": b["title"], "state": "owned" if b["owned"] else "missing", "left": 1})
    return {"count": len(items), "items": items[:50]}
