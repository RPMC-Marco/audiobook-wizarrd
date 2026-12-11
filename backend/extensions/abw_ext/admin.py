"""Administrator-only read tools. Each call is explicitly scoped. Nothing here writes or switches identity."""
from __future__ import annotations

from datetime import date

from . import access, intelligence, store

ISOLATION = (
    "This result applies only to this request. Personal tools still use the authenticated account. "
    "Do not mix this data into later personal recommendations unless the user asks again."
)

_PUBLIC_COLS = "id, name, role, abs_user_id, abs_name, abs_active"
_INCLUDE = ("progress", "sessions", "stats", "ratings", "queue", "series", "taste")
_URGENCY = {
    "listening_gap": 0,
    "next_missing": 1,
    "released_gap": 2,
    "waiting": 3,
    "caught_up": 4,
}


def _schema(description: str, props: dict | None = None, required: list | None = None) -> dict:
    schema: dict = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"description": description, "schema": schema, "admin": True}


def _require_admin(user: dict | None) -> None:
    if (user or {}).get("role") != "admin":
        raise PermissionError("Dieses Werkzeug ist nur für Administratoren")


def _row(r) -> dict:
    linked = bool(r["abs_user_id"]) and r["abs_active"] != 0
    return {
        "id": r["id"], "name": r["name"], "role": r["role"], "linked": linked,
        "linked_name": r["abs_name"] if linked else None,
        "abs_user_id": r["abs_user_id"] if linked else None,
    }


def _subject_user(row) -> dict:
    public = _row(row)
    return {
        "id": public["id"], "name": public["name"], "role": public["role"],
        "abs_user_id": public["abs_user_id"], "abs_name": public["linked_name"],
    }


def _caller(user: dict) -> dict:
    return {"id": user.get("id"), "name": user.get("name"), "role": user.get("role")}


def _envelope(user: dict, scope: str, subject: dict | None = None, **extra) -> dict:
    body = {"scope": scope, "caller": _caller(user), "isolation": ISOLATION, **extra}
    if subject is not None:
        body["subject"] = subject
    return body


def _users():
    from abw import db
    return [dict(r) for r in db.conn().execute(f"SELECT {_PUBLIC_COLS} FROM user ORDER BY name COLLATE NOCASE")]


def _by_id(uid: int):
    from abw import db
    return db.conn().execute(f"SELECT {_PUBLIC_COLS} FROM user WHERE id=?", (uid,)).fetchone()


def _resolve(args: dict) -> dict:
    """Require an explicit user or user_id. Never the caller, never every account."""
    raw_id, raw_name = args.get("user_id"), (args.get("user") or "").strip()
    if raw_id is None and not raw_name:
        raise ValueError("Benutzer angeben (user oder user_id). Ohne Angabe kein anderer Benutzer und nicht alle.")
    row_id = None
    if raw_id is not None:
        try:
            uid = int(raw_id)
        except (TypeError, ValueError):
            raise ValueError("user_id muss eine Zahl sein") from None
        row_id = _by_id(uid)
        if row_id is None:
            raise ValueError("Unbekannter Benutzer")
    row_name = None
    if raw_name:
        from abw import db
        c = db.conn()
        exact = c.execute(f"SELECT {_PUBLIC_COLS} FROM user WHERE name=? COLLATE NOCASE", (raw_name,)).fetchall()
        if len(exact) == 1:
            row_name = exact[0]
        elif len(exact) > 1:
            raise ValueError("Mehrere Benutzer passen: " + ", ".join(r["name"] for r in exact))
        else:
            abs_hits = c.execute(
                f"SELECT {_PUBLIC_COLS} FROM user WHERE abs_name=? COLLATE NOCASE AND abs_user_id IS NOT NULL",
                (raw_name,)).fetchall()
            if len(abs_hits) == 1:
                row_name = abs_hits[0]
            elif len(abs_hits) > 1:
                raise ValueError("Mehrere Benutzer passen: " + ", ".join(sorted(r["name"] for r in abs_hits)))
            else:
                raise ValueError("Unbekannter Benutzer")
    if row_id is not None and row_name is not None and row_id["id"] != row_name["id"]:
        raise ValueError("user und user_id zeigen auf verschiedene Konten")
    return dict(row_id or row_name)


def _include(args: dict) -> set[str]:
    raw = args.get("include")
    if raw is None:
        return set(_INCLUDE)
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise ValueError("include muss eine nicht leere Liste sein")
    wanted = set()
    for item in raw:
        if item not in _INCLUDE:
            raise ValueError(f"Unbekannter Berichtsteil: {item}")
        wanted.add(item)
    return wanted


def _vol(b: dict) -> dict:
    return {k: b.get(k) for k in ("id", "title", "sequence", "asin", "progress", "finished", "release_date", "owned", "state")}


def _series_for(subject: dict) -> list[dict]:
    today = date.today().isoformat()
    books = intelligence._books(subject["id"])
    graph = store.series_graph(subject["id"])
    rows = []
    for sid, group in intelligence._by_series(books).items():
        started = [b for b in group if b["finished"] or (b.get("progress") or 0)]
        if not started:
            continue
        s = graph[sid]
        owned = [b for b in group if b["owned"]]
        finished = [b for b in owned if b["finished"]]
        listening = [b for b in owned if not b["finished"] and (b.get("progress") or 0)]
        available = [b for b in owned if not b["finished"] and not (b.get("progress") or 0)]
        missing = [b for b in group if not b["owned"] and (b.get("release_date") or "")[:10] <= today]
        upcoming = [b for b in group if not b["owned"] and (b.get("release_date") or "9999")[:10] > today]
        current = max(listening, key=lambda b: b.get("progress") or 0, default=None)
        if listening and missing:
            urgency = "listening_gap"
        elif finished and missing and not available and not listening:
            urgency = "next_missing"
        elif missing:
            urgency = "released_gap"
        elif upcoming and not missing:
            urgency = "waiting"
        else:
            urgency = "caught_up"
        rows.append({
            "series_id": sid, "name": s["name"], "author": s.get("author"),
            "finished_count": len(finished), "in_progress_count": len(listening),
            "finished": [_vol(b) for b in finished],
            "in_progress": [_vol(b) for b in listening],
            "available_next": [_vol(b) for b in available],
            "missing_released": [_vol(b) for b in missing],
            "upcoming": [_vol(b) for b in upcoming],
            "current": _vol(current) if current else None,
            "urgency": urgency,
        })
    rows.sort(key=lambda r: (_URGENCY[r["urgency"]], r["name"] or ""))
    return rows


def _progress_page(args: dict, subject: dict) -> dict:
    which = args.get("status") or "all"
    if which not in ("finished", "in_progress", "all"):
        raise ValueError("status must be finished, in_progress, or all")
    books = {b["id"]: b for b in store.visible_books(subject["id"])}
    out = []
    for row in store.progress_rows(subject["id"]):
        b = books.get(row["book_id"])
        if not b:
            continue
        finished = bool(row["finished"])
        if which == "finished" and not finished:
            continue
        if which == "in_progress" and (finished or not row["progress"]):
            continue
        out.append({**access._brief(b), "progress": row["progress"], "finished": finished, "updated": row["updated"]})
    limit = store._cap(args.get("limit"), 200, 500)
    offset = max(int(args.get("offset") or 0), 0)
    page = out[offset:offset + limit]
    return {
        "status": which, "total": len(out), "count": len(page), "offset": offset,
        "truncated": offset + len(page) < len(out), "empty": len(out) == 0, "books": page,
    }


def list_users(args: dict, user: dict) -> dict:
    _require_admin(user)
    q = (args.get("query") or "").strip().casefold()
    rows = [_row(r) for r in _users()]
    if q:
        rows = [r for r in rows if q in (r["name"] or "").casefold() or q in (r.get("linked_name") or "").casefold()]
    return _envelope(user, "accounts", users=rows, total=len(rows), query=q or None)


def user_listening(args: dict, user: dict) -> dict:
    _require_admin(user)
    row = _resolve(args)
    subject = _subject_user(row)
    public = _row(row)
    wanted = _include(args)
    body = _envelope(user, "user", public)
    if "progress" in wanted:
        body["progress"] = _progress_page(args, subject)
    if "sessions" in wanted:
        body["sessions"] = access.my_sessions(args, subject)
    if "stats" in wanted:
        body["stats"] = access.my_stats(args, subject)
    if "ratings" in wanted:
        body["ratings"] = access.my_ratings(args, subject)
    if "queue" in wanted:
        body["queue"] = access.reading_queue(args, subject)
    if "series" in wanted:
        series = _series_for(subject)
        body["series"] = {"count": len(series), "items": series}
        body["series_gaps"] = intelligence.series_gaps(args, subject)
        body["stalled"] = intelligence.stalled_report(args, subject)
    if "taste" in wanted:
        body["taste"] = intelligence.taste(args, subject)
    return body


def listening_overview(args: dict, user: dict) -> dict:
    _require_admin(user)
    if args.get("scope") != "all":
        raise ValueError("scope=all ist nötig für den Gesamtbericht. Ohne scope keine Auswertung über alle Benutzer.")
    today = date.today().isoformat()
    accounts = [_row(r) for r in _users()]
    listeners = []
    popular_books: dict[int, dict] = {}
    popular_series: dict[int, dict] = {}
    current = []
    missing_hits: dict[int, dict] = {}
    for acc in accounts:
        subject = _subject_user(_by_id(acc["id"]))
        rows = store.progress_rows(subject["id"])
        books = {b["id"]: b for b in store.visible_books(subject["id"])}
        finished = in_prog = 0
        for row in rows:
            b = books.get(row["book_id"])
            if not b:
                continue
            if row["finished"]:
                finished += 1
                pb = popular_books.setdefault(
                    b["id"], {"book_id": b["id"], "title": b["title"], "series": b.get("series"),
                              "series_id": b.get("series_id"), "finished_listeners": 0, "in_progress_listeners": 0})
                pb["finished_listeners"] += 1
            elif row["progress"]:
                in_prog += 1
                current.append({"user_id": acc["id"], "name": acc["name"], "book_id": b["id"],
                                "title": b["title"], "series": b.get("series"), "progress": row["progress"]})
                pb = popular_books.setdefault(
                    b["id"], {"book_id": b["id"], "title": b["title"], "series": b.get("series"),
                              "series_id": b.get("series_id"), "finished_listeners": 0, "in_progress_listeners": 0})
                pb["in_progress_listeners"] += 1
        hours = store.listening_hours(subject)
        listeners.append({
            "id": acc["id"], "name": acc["name"], "linked": hours.get("linked"),
            "hours_7": hours.get("hours_7"), "finished": finished, "in_progress": in_prog,
            "no_progress": finished == 0 and in_prog == 0,
        })
        for item in _series_for(subject):
            sid = item["series_id"]
            ps = popular_series.setdefault(
                sid, {"series_id": sid, "name": item["name"], "author": item.get("author"),
                      "listeners": 0, "in_progress_listeners": 0})
            ps["listeners"] += 1
            if item["in_progress_count"]:
                ps["in_progress_listeners"] += 1
            for miss in item["missing_released"]:
                mid = miss["id"]
                mh = missing_hits.setdefault(
                    mid, {"book_id": mid, "title": miss.get("title"), "series": item["name"],
                          "series_id": sid, "release_date": miss.get("release_date"),
                          "asin": miss.get("asin"), "listeners": [], "released": (miss.get("release_date") or "")[:10] <= today})
                if acc["name"] not in mh["listeners"]:
                    mh["listeners"].append(acc["name"])

    books_out = sorted(popular_books.values(), key=lambda r: (-r["finished_listeners"], -r["in_progress_listeners"], r["title"] or ""))
    series_out = sorted(popular_series.values(), key=lambda r: (-r["listeners"], -r["in_progress_listeners"], r["name"] or ""))
    missing_out = sorted(missing_hits.values(), key=lambda r: (-len(r["listeners"]), r["series"] or "", r["title"] or ""))
    multi = [m for m in missing_out if len(m["listeners"]) > 1]
    current.sort(key=lambda r: (-(r["progress"] or 0), r["name"] or ""))
    return _envelope(
        user, "all",
        users=listeners,
        user_count=len(listeners),
        popular_books={"total": len(books_out), "truncated": len(books_out) > 50, "items": books_out[:50]},
        popular_series={"total": len(series_out), "truncated": len(series_out) > 50, "items": series_out[:50]},
        currently_listening={"total": len(current), "truncated": len(current) > 50, "items": current[:50]},
        missing_for_active={"total": len(missing_out), "truncated": len(missing_out) > 50, "items": missing_out[:50]},
        missing_multi_user={"total": len(multi), "truncated": len(multi) > 50, "items": multi[:50]},
        note="Global totals are not an input to personal taste or start_next.",
    )


def register(register_tool) -> None:
    specs = {
        "list_users": (_schema(
            "Konten auflisten (id, Name, Rolle, verknüpftes Audiobookshelf-Konto). Keine Passwörter oder Schlüssel. "
            "Nur Administratoren. Gilt nur für diese Anfrage.",
            {"query": {"type": "string"}}), list_users),
        "user_listening": (_schema(
            "Hördaten eines ausdrücklich genannten Benutzers (user oder user_id Pflicht). "
            "Fortschritt, Sitzungen, Bewertungen, Leseliste, Serienlücken und Geschmack. Nur diese Anfrage, nur lesen. "
            "Persönliche Werkzeuge bleiben beim angemeldeten Konto.",
            {"user": {"type": "string"}, "user_id": {"type": "integer"},
             "include": {"type": "array", "items": {"type": "string"}},
             "status": {"type": "string"}, "limit": {"type": "integer"}, "offset": {"type": "integer"}}), user_listening),
        "listening_overview": (_schema(
            "Höraktivität aller Benutzer. Pflicht: scope=all. Ohne scope keine Gesamtauswertung. "
            "Nicht als Eingabe für persönliche Empfehlungen verwenden. Nur Administratoren, nur lesen.",
            {"scope": {"type": "string", "enum": ["all"]}}, ["scope"]), listening_overview),
    }
    for name, (spec, handler) in specs.items():
        register_tool(name, spec, handler)
