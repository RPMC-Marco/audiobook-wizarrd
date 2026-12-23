"""Lesende MCP-Werkzeuge rund ums Hören: Bestand durchsuchen, Hörfortschritt, Sitzungen, Hörstunden, Leseliste, Bewertungen,
Geschmack, Serienlücken und liegengebliebene Bücher. Für Administratoren dieselben Daten eines ausdrücklich genannten
Mitglieds und eine Übersicht über alle, wie der Hörverlauf in der Oberfläche.
Persönliche Werkzeuge gelten immer für das angemeldete Konto; ein Aufruf für ein anderes Mitglied ändert daran nichts.
Nichts hier schreibt. Vorlage: Erweiterung abw_ext aus dem Fork von RPMC-Marco (GPL-3.0)."""
from datetime import date, datetime, timedelta, timezone

from . import __version__, db

NEARLY = 0.9  # ab diesem Anteil gilt ein Buch als fast fertig
MISSING = ("missing", "searching", "failed")  # erschienen und weder im Bestand noch unterwegs


def _int(args: dict, key: str, default: int, top: int | None = None, low: int = 1) -> int:
    try:
        n = int(args[key] if args.get(key) is not None else default)
    except (TypeError, ValueError):
        raise ValueError(f"{key} muss eine Zahl sein") from None
    n = max(n, low)
    return min(n, top) if top else n


def _num(args: dict, key: str, default: float) -> float:
    try:
        return float(args[key] if args.get(key) is not None else default)
    except (TypeError, ValueError):
        raise ValueError(f"{key} muss eine Zahl sein") from None


def _days(stamp: str | None) -> float:
    try:
        then = datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return 10**6
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds() / 86400


USER_COLS = "id, name, role, abs_user_id, abs_name, abs_active"


def _who(row) -> dict:
    """Konto mit verknüpftem Audiobookshelf-Konto (abs). Ausgeschaltete Verknüpfung (abs_active 0) gilt als keine."""
    linked = bool(row["abs_user_id"]) and row["abs_active"] != 0
    return {"id": row["id"], "name": row["name"], "role": row["role"], "abs": row["abs_user_id"] if linked else None,
            "abs_name": row["abs_name"] if linked else None}


def subject(user_id: int | None) -> dict:
    row = db.conn().execute(f"SELECT {USER_COLS} FROM user WHERE id=?", (user_id,)).fetchone() if user_id else None
    return _who(row) if row else {"id": user_id, "name": None, "role": None, "abs": None, "abs_name": None}


class View:
    """Serien und Bücher, wie das Konto sie sieht (ohne Bibliotheken, die es in Audiobookshelf nicht sieht), mit seinem Fortschritt.
    Ein Band gilt auch als vorhanden, wenn dasselbe Hörbuch als Doppel im Bestand liegt (Zustand owned)."""

    def __init__(self, who: dict, load):
        self.who = who
        self.graph = load(who["id"])
        prog = {r["book_id"]: r for r in db.conn().execute(
            "SELECT book_id, progress, finished, updated FROM user_progress WHERE user_id=?", (who["id"],))}
        self.books = []
        for s in self.graph.values():
            for e in s["editions"]:
                for b, st in zip(e["_books"], e["_states"]):
                    p = prog.get(b["id"])
                    self.books.append({
                        "id": b["id"], "title": b["title"], "author": b["author"], "narrator": b["narrator"], "series": e["name"],
                        "series_id": s["id"], "series_author": s.get("author"), "sequence": b["sequence"], "lang": e["lang"],
                        "state": st, "owned": bool(b["owned"]) or st == "owned", "runtime_min": b["runtime_min"], "release_date": b["release_date"],
                        "progress": p["progress"] if p else None, "finished": bool(p and p["finished"]), "updated": p["updated"] if p else None,
                    })


BRIEF = ("id", "title", "author", "narrator", "series", "series_id", "sequence", "lang", "state", "progress", "finished", "runtime_min")


def _brief(b: dict) -> dict:
    return {k: b[k] for k in BRIEF}


def _series_id(args: dict) -> int:
    try:
        return int(args["series_id"])
    except (TypeError, ValueError):
        raise ValueError("series_id muss eine Zahl sein") from None


# Persönlich: who ist immer das angemeldete Konto, ausser ein Administrator fragt über user_listening nach einem Mitglied

def server_info(args: dict, who: dict, load) -> dict:
    return {"version": __version__, "user": who["name"], "role": who["role"], "linked": bool(who["abs"]), "linked_name": who["abs_name"]}


def search_library(args: dict, who: dict, load) -> dict:
    want = {k: db.norm(args.get(k) or "") for k in ("title", "author", "series", "narrator")}
    if not any(want.values()):
        raise ValueError("Titel, Autor, Serie oder Sprecher angeben")
    hits = [b for b in View(who, load).books if all(not v or v in db.norm(b[k] or "") for k, v in want.items())]
    return {"count": len(hits), "books": [_brief(b) for b in hits[:_int(args, "limit", 30, 30)]]}


def get_item(args: dict, who: dict, load) -> dict:
    try:
        book_id = int(args["book_id"])
    except (TypeError, ValueError):
        raise ValueError("book_id muss eine Zahl sein") from None
    b = next((b for b in View(who, load).books if b["id"] == book_id), None)
    if not b:
        raise LookupError("Buch nicht gefunden")
    return {**_brief(b), "release_date": b["release_date"], "updated": b["updated"]}


def series_detail(args: dict, who: dict, load) -> dict:
    v = View(who, load)
    sid = _series_id(args)
    s = v.graph.get(sid)
    if not s:
        raise LookupError("Serie nicht gefunden")
    books = [b for b in v.books if b["series_id"] == sid]
    eds = [{"id": e["id"], "lang": e["lang"], "name": e["name"], "monitored": e["monitored"], "owned": e["owned"], "missing": e["missing"],
            "upcoming": e["upcoming"], "books": [{**_brief(b), "release_date": b["release_date"]} for b in books if b["series"] == e["name"] and b["lang"] == e["lang"]]}
           for e in s["editions"]]
    return {"id": sid, "name": s["name"], "author": s.get("author"), "owned": s["owned"], "listened": s["listened"], "missing": s["missing"], "editions": eds}


def my_progress(args: dict, who: dict, load, top: int = 100) -> dict:
    which = args.get("status") or "all"
    if which not in ("finished", "in_progress", "all"):
        raise ValueError("status muss finished, in_progress oder all sein")
    rows = [b for b in View(who, load).books if b["updated"] and (b["finished"] or b["progress"])]
    if which == "finished":
        rows = [b for b in rows if b["finished"]]
    elif which == "in_progress":
        rows = [b for b in rows if not b["finished"]]
    rows.sort(key=lambda b: b["updated"], reverse=True)
    off = _int(args, "offset", 0, low=0)
    page = rows[off:off + _int(args, "limit", top, top)]
    return {"status": which, "total": len(rows), "offset": off, "truncated": off + len(page) < len(rows),
            "books": [{**_brief(b), "updated": b["updated"]} for b in page]}


def my_sessions(args: dict, who: dict, load) -> dict:
    if not who["abs"]:
        return {"linked": False, "total": 0, "sessions": []}
    c = db.conn()
    off = _int(args, "offset", 0, low=0)
    rows = c.execute("SELECT title, author, day, started, seconds FROM listen_session WHERE abs_user_id=? AND seconds>0"
                     " ORDER BY started DESC LIMIT ? OFFSET ?", (who["abs"], _int(args, "limit", 20, 50), off))
    total = c.execute("SELECT COUNT(*) FROM listen_session WHERE abs_user_id=? AND seconds>0", (who["abs"],)).fetchone()[0]
    return {"linked": True, "total": total, "offset": off, "sessions": [dict(r) for r in rows]}


def my_stats(args: dict, who: dict, load) -> dict:
    """Hörstunden des verknüpften Kontos. Die Woche wie in den Kennzahlen: der Tag vor sieben Tagen bis heute."""
    if not who["abs"]:
        return {"linked": False, "hours_7": 0, "hours_30": 0, "hours_365": 0, "hours_all": 0}
    c, today = db.conn(), date.today()

    def hours(days: int | None) -> float:
        since = (today - timedelta(days=days)).isoformat() if days else ""
        sec = c.execute("SELECT COALESCE(SUM(seconds),0) FROM listen_session WHERE abs_user_id=? AND day>=?", (who["abs"], since)).fetchone()[0]
        return round(sec / 3600, 1)

    return {"linked": True, "hours_7": hours(7), "hours_30": hours(30), "hours_365": hours(365), "hours_all": hours(None)}


def reading_queue(args: dict, who: dict, load) -> dict:
    """Nur lesen: toread.overview räumt fertig gehörte Einträge weg, darum hier die Liste direkt."""
    from . import toread
    v = View(who, load)
    editions = {e["id"]: (s, e) for s in v.graph.values() for e in s["editions"]}
    books = {b["id"]: b for b in v.books}
    items = []
    from . import lists
    for r in db.conn().execute("SELECT kind, ref_id, pos FROM playlist_item WHERE list_id=? ORDER BY pos", (lists.current(who["id"]),)):
        if r["kind"] == "edition" and r["ref_id"] in editions:
            s, e = editions[r["ref_id"]]
            nxt = toread.next_of(e)
            if nxt:
                b, st, left = nxt
                items.append({"kind": "series", "series_id": s["id"], "series": e["name"], "book_id": b["id"], "title": b["title"], "state": st, "left": left})
        elif r["kind"] == "book" and r["ref_id"] in books:
            b = books[r["ref_id"]]
            items.append({"kind": "book", "series_id": b["series_id"], "series": b["series"], "book_id": b["id"], "title": b["title"], "state": b["state"], "left": 1})
    return {"count": len(items), "items": items[:50]}


def my_ratings(args: dict, who: dict, load) -> dict:
    from . import ratings
    rated = [{"book_id": r["id"], "title": r["title"], "series": r.get("series"), "stars": r.get("stars")} for r in ratings.mine(who["id"])[:40]]
    unrated = [{"book_id": b["id"], "title": b["title"], "series": g.get("series")} for g in ratings.open_list(who["id"])[:20] for b in g["books"][:10]]
    return {"ratings": rated, "unrated_finished": unrated}


def check_owned(args: dict, who: dict, load) -> dict:
    queries = args.get("queries")
    if not isinstance(queries, list) or not queries:
        raise ValueError("queries muss eine Liste mit Titel und Autor sein")
    if len(queries) > 20:
        raise ValueError("Höchstens 20 Titel auf einmal")
    owned = [b for b in View(who, load).books if b["owned"]]
    out = []
    for q in queries:
        title = (q.get("title") if isinstance(q, dict) else q) or ""
        author = db.norm((q.get("author") if isinstance(q, dict) else "") or "")
        nt = db.norm(title)
        if not nt:
            raise ValueError("Jeder Eintrag braucht einen Titel")
        mine = [b for b in owned if not author or author in db.norm(b["author"] or "") or author in db.norm(b["series_author"] or "")]
        exact = [b for b in mine if db.norm(b["title"]) == nt]
        series = [b for b in mine if db.norm(b["series"] or "") == nt]
        hit = exact[0] if len(exact) == 1 else None
        conf = "exact" if hit else "possible" if exact else "series" if series else "none"
        first = hit or (exact or series or [None])[0]
        out.append({"title": title, "owned": conf != "none", "confidence": conf, "book_id": hit["id"] if hit else None,
                    "series": first["series"] if first else None, "series_id": first["series_id"] if first else None})
    return {"results": out}


def _stalled(books: list[dict], days: float, percent: float) -> tuple[list[dict], list[dict]]:
    """Angefangen und seit days Tagen nicht weitergehört: kaum begonnen (bis percent) oder pausiert (auch kurz vor Schluss)."""
    barely, paused = [], []
    for b in books:
        p = b["progress"] or 0
        if not b["owned"] or b["finished"] or p <= 0 or _days(b["updated"]) < days:
            continue
        item = {"book_id": b["id"], "title": b["title"], "series": b["series"], "series_id": b["series_id"], "progress": p,
                "nearly_finished": p >= NEARLY, "updated": b["updated"]}
        (barely if p <= percent / 100 else paused).append(item)
    return barely[:20], paused[:20]


def _series_rows(v: View) -> list[dict]:
    groups: dict[int, list[dict]] = {}
    for b in v.books:
        groups.setdefault(b["series_id"], []).append(b)
    rows = []
    for sid, group in groups.items():
        s = v.graph[sid]
        owned = [b for b in group if b["owned"]]
        rows.append({"series_id": sid, "name": s["name"], "author": s.get("author"),
                     "finished": sum(1 for b in owned if b["finished"]),
                     "unheard_owned": sum(1 for b in owned if not b["finished"] and not b["progress"]),
                     "partial": sum(1 for b in owned if not b["finished"] and b["progress"]),
                     "missing": s["missing"], "upcoming": sum(e["upcoming"] for e in s["editions"] if e["monitored"]),
                     "nearly_finished": [b["title"] for b in owned if not b["finished"] and (b["progress"] or 0) >= NEARLY]})
    return rows


def _rank(finished: list[dict], key: str, top: int) -> list[dict]:
    acc: dict[str, dict] = {}
    for b in finished:
        name = (b.get(key) or "").strip()
        if not name or name == "Unbekannt":
            continue
        row = acc.setdefault(name, {"name": name, "finished": 0, "hours": 0.0})
        row["finished"] += 1
        row["hours"] = round(row["hours"] + (b["runtime_min"] or 0) / 60, 1)
    return sorted(acc.values(), key=lambda r: (-r["finished"], -r["hours"], r["name"]))[:top]


def taste(args: dict, who: dict, load, v: View | None = None) -> dict:
    top = _int(args, "top_n", 15, 50)
    v = v or View(who, load)
    finished = [b for b in v.books if b["finished"] and b["owned"]]
    out = {"authors": _rank(finished, "author", top), "narrators": _rank(finished, "narrator", top),
           "series": _rank(finished, "series", top),
           "in_progress": [{"book_id": b["id"], "title": b["title"], "series": b["series"], "progress": b["progress"]}
                           for b in v.books if b["owned"] and not b["finished"] and b["progress"]][:20]}
    if args.get("include_catalogue"):
        from . import foryou
        try:
            srcs = foryou.sources(who["id"])
            genres, tags = foryou.profile(who["id"]), foryou.tag_profile(srcs) if srcs else {}
        except Exception:  # noqa: BLE001 - ohne Katalog bleibt der Rest der Antwort brauchbar
            genres, tags = {}, {}
        out["genres"] = [{"name": k, "share": round(x, 2)} for k, x in sorted(genres.items(), key=lambda kv: -kv[1])[:top]]
        out["audible_tags"] = [{"name": k, "share": round(x, 2)} for k, x in sorted(tags.items(), key=lambda kv: -kv[1])[:top]]
    return out


def series_gaps(args: dict, who: dict, load, v: View | None = None) -> dict:
    rows = [r for r in _series_rows(v or View(who, load)) if r["finished"] and r["missing"]]
    # Ohne ungehörten Band im Bestand zuerst: dort wartet man auf den fehlenden
    rows.sort(key=lambda r: (r["unheard_owned"] > 0, -r["finished"], r["name"]))
    return {"series": [{**r, "shelf_empty": r["unheard_owned"] == 0} for r in rows[:50]]}


def binge_ready(args: dict, who: dict, load) -> dict:
    need = _int(args, "binge_unheard", 4, low=1)
    rows = [{**r, "unfinished_owned": r["unheard_owned"] + r["partial"]} for r in _series_rows(View(who, load))
            if r["finished"] and r["unheard_owned"] + r["partial"] >= need]
    rows.sort(key=lambda r: -r["unfinished_owned"])
    return {"minimum_unfinished": need, "series": rows[:30]}


def stalled_report(args: dict, who: dict, load, v: View | None = None) -> dict:
    v = v or View(who, load)
    days, percent = _num(args, "stalled_days", 60), _num(args, "abandoned_percent", 5)
    barely, paused = _stalled(v.books, days, percent)
    waiting = [{"series_id": r["series_id"], "name": r["name"], "missing": r["missing"], "upcoming": r["upcoming"]} for r in _series_rows(v)
               if r["finished"] and not r["unheard_owned"] and not r["partial"] and (r["missing"] or r["upcoming"])]
    return {"stalled_days": days, "abandoned_percent": percent, "barely_started": barely, "paused": paused, "waiting": waiting[:30]}


def start_next(args: dict, who: dict, load) -> dict:
    v = View(who, load)
    top = _int(args, "top_n", 15, 50)
    authors = {a["name"].casefold() for a in taste({"top_n": top}, who, load, v)["authors"]}
    rows = [r for r in _series_rows(v) if not r["finished"] and not r["partial"] and r["unheard_owned"]
            and (r["author"] or "").casefold() in authors]
    rows.sort(key=lambda r: (bool(r["missing"] or r["upcoming"]), r["name"]))  # vollständige Serien zuerst
    return {"suggestion": rows[0] if rows else None, "unstarted": rows[:top]}


# Administratoren: andere Mitglieder, je Aufruf ausdrücklich genannt

def _resolve(args: dict) -> dict:
    """Mitglied aus user_id oder user (ABW- oder Audiobookshelf-Name). Ohne Angabe ein Fehler, nie das eigene Konto oder alle."""
    c = db.conn()
    by_id = by_name = None
    if args.get("user_id") is not None:
        try:
            by_id = c.execute(f"SELECT {USER_COLS} FROM user WHERE id=?", (int(args["user_id"]),)).fetchone()
        except (TypeError, ValueError):
            raise ValueError("user_id muss eine Zahl sein") from None
        if not by_id:
            raise LookupError("Unbekannter Benutzer")
    name = (args.get("user") or "").strip()
    if name:
        rows = c.execute(f"SELECT {USER_COLS} FROM user WHERE name=? COLLATE NOCASE", (name,)).fetchall() or c.execute(
            f"SELECT {USER_COLS} FROM user WHERE abs_name=? COLLATE NOCASE AND abs_user_id IS NOT NULL", (name,)).fetchall()
        if not rows:
            raise LookupError("Unbekannter Benutzer")
        if len(rows) > 1:
            raise ValueError("Mehrere Benutzer passen: " + ", ".join(sorted(r["name"] for r in rows)))
        by_name = rows[0]
    if not by_id and not by_name:
        raise ValueError("Benutzer angeben (user oder user_id)")
    if by_id and by_name and by_id["id"] != by_name["id"]:
        raise ValueError("user und user_id zeigen auf verschiedene Konten")
    return _who(by_id or by_name)


def list_users(args: dict, who: dict, load) -> dict:
    q = (args.get("query") or "").strip().casefold()
    rows = [_who(r) for r in db.conn().execute(f"SELECT {USER_COLS} FROM user ORDER BY name COLLATE NOCASE")]
    rows = [{"id": r["id"], "name": r["name"], "role": r["role"], "linked": bool(r["abs"]), "linked_name": r["abs_name"]} for r in rows
            if not q or q in r["name"].casefold() or q in (r["abs_name"] or "").casefold()]
    return {"total": len(rows), "users": rows}


PARTS = ("progress", "sessions", "stats", "ratings", "queue", "series", "taste")


def user_listening(args: dict, who: dict, load) -> dict:
    other = _resolve(args)
    want = args.get("include") or list(PARTS)
    want = [want] if isinstance(want, str) else want
    if not isinstance(want, list) or any(p not in PARTS for p in want):
        raise ValueError("include kennt nur: " + ", ".join(PARTS))
    graph = load(other["id"])
    one = lambda _uid: graph  # noqa: E731 - alle Teile mit derselben, nur einmal geladenen Ansicht
    v = View(other, one)
    body = {"user": {"id": other["id"], "name": other["name"], "linked": bool(other["abs"]), "linked_name": other["abs_name"]}}
    if "progress" in want:
        body["progress"] = my_progress(args, other, one, top=500)
    if "sessions" in want:
        body["sessions"] = my_sessions({}, other, one)
    if "stats" in want:
        body["stats"] = my_stats({}, other, one)
    if "ratings" in want:
        body["ratings"] = my_ratings({}, other, one)
    if "queue" in want:
        body["queue"] = reading_queue({}, other, one)
    if "series" in want:
        body["series_gaps"] = series_gaps(args, other, one, v)
        body["stalled"] = stalled_report(args, other, one, v)
    if "taste" in want:
        body["taste"] = taste(args, other, one, v)
    return body


def listening_overview(args: dict, who: dict, load) -> dict:
    """Alle Mitglieder: Hörstunden, laufende Bücher, beliebte Serien und fehlende Bände in Serien, die mehrere hören."""
    users, series, current, missing = [], {}, [], {}
    today = date.today().isoformat()
    graph = load(who["id"])  # die Bibliothek, wie der Administrator sie sieht, einmal geladen; je Mitglied nur sein Fortschritt
    for r in db.conn().execute(f"SELECT {USER_COLS} FROM user ORDER BY name COLLATE NOCASE"):
        other = _who(r)
        v = View(other, lambda _uid: graph)
        heard = [b for b in v.books if b["finished"] or b["progress"]]
        users.append({"id": other["id"], "name": other["name"], "linked": bool(other["abs"]), "hours_7": my_stats({}, other, load)["hours_7"],
                      "finished": sum(1 for b in heard if b["finished"]), "in_progress": sum(1 for b in heard if not b["finished"])})
        current += [{"user": other["name"], "book_id": b["id"], "title": b["title"], "series": b["series"], "progress": b["progress"],
                     "updated": b["updated"]} for b in heard if not b["finished"] and b["owned"] and _days(b["updated"]) < 30]
        for sid in {b["series_id"] for b in heard}:
            row = series.setdefault(sid, {"series_id": sid, "name": v.graph[sid]["name"], "author": v.graph[sid].get("author"), "listeners": []})
            row["listeners"].append(other["name"])
            for b in v.books:
                if b["series_id"] == sid and b["state"] in MISSING and (b["release_date"] or "9999") <= today:
                    m = missing.setdefault(b["id"], {"book_id": b["id"], "title": b["title"], "series": b["series"], "sequence": b["sequence"],
                                                     "release_date": b["release_date"], "state": b["state"], "listeners": []})
                    m["listeners"].append(other["name"])
    by_count = lambda rows: sorted(rows, key=lambda x: (-len(x["listeners"]), x.get("name") or x.get("series") or ""))  # noqa: E731
    current.sort(key=lambda x: x["updated"] or "", reverse=True)
    return {"users": users, "popular_series": by_count(series.values())[:50], "currently_listening": current[:50],
            "missing_for_listeners": by_count(missing.values())[:50]}


def open_reports(args: dict, who: dict, load) -> dict:
    """Gemeldete Probleme an Büchern (offen oder abgeschlossen), neueste zuerst."""
    from . import reports
    state = "closed" if args.get("state") == "closed" else "open"
    keys = ("id", "book_id", "title", "series", "sequence", "reason", "reason_text", "note", "position", "user_name", "created", "state", "answer")
    return {"open": reports.count(), "items": [{k: r.get(k) for k in keys} for r in reports.listing(state, _int(args, "limit", 50, 200))]}


def _spec(text: str, props: dict | None = None, required: list | None = None, admin: bool = False) -> dict:
    schema: dict = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"description": text, "schema": schema, **({"admin": True} if admin else {})}


_PAGE = {"limit": {"type": "integer"}, "offset": {"type": "integer"}}
_STALL = {"stalled_days": {"type": "number", "description": "Tage ohne Weiterhören, ab denen ein Buch liegengeblieben ist (Standard 60)"},
          "abandoned_percent": {"type": "number", "description": "Bis zu diesem Prozentsatz gilt ein Buch als kaum begonnen (Standard 5)"}}
_TOP = {"top_n": {"type": "integer", "description": "Wie viele Einträge je Liste (Standard 15)"}}
_STATUS = {"status": {"type": "string", "enum": ["finished", "in_progress", "all"], "default": "all"}}

TOOLS = {
    "server_info": _spec("ABW-Version, das angemeldete Konto mit Rolle und ob ein Audiobookshelf-Konto verknüpft ist."),
    "search_library": _spec("Bücher der Bibliothek nach Titel, Autor, Serie oder Sprecher suchen, mit Hörfortschritt des Benutzers. Höchstens 30.",
                            {"title": {"type": "string"}, "author": {"type": "string"}, "series": {"type": "string"},
                             "narrator": {"type": "string"}, "limit": {"type": "integer"}}),
    "get_item": _spec("Ein Buch (book_id) mit Zustand und Hörfortschritt des Benutzers.", {"book_id": {"type": "integer"}}, ["book_id"]),
    "series_detail": _spec("Eine Serie (series_id aus find_series): Fassungen und alle Bände mit Zustand und Hörfortschritt des Benutzers.",
                           {"series_id": {"type": "integer"}}, ["series_id"]),
    "my_progress": _spec("Hörfortschritt des Benutzers, zuletzt gehörte zuerst: fertig gehört, angefangen oder beides.", {**_STATUS, **_PAGE}),
    "my_sessions": _spec("Hörsitzungen des verknüpften Audiobookshelf-Kontos, neueste zuerst. Leer, wenn kein Konto verknüpft ist.", _PAGE),
    "my_stats": _spec("Hörstunden des verknüpften Kontos in den letzten 7, 30 und 365 Tagen und insgesamt."),
    "reading_queue": _spec("Die aktuelle Wiedergabeliste des Benutzers mit dem jeweils nächsten Band."),
    "my_ratings": _spec("Sterne des Benutzers und fertig gehörte Bücher, die er noch nicht bewertet hat."),
    "check_owned": _spec("Prüfen, ob Titel schon in der Bibliothek sind (Buchtitel oder Serienname, optional mit Autor). Höchstens 20.",
                         {"queries": {"type": "array", "items": {"type": "object", "properties": {"title": {"type": "string"}, "author": {"type": "string"}}}}},
                         ["queries"]),
    "taste": _spec("Geschmack aus fertig gehörten Büchern: Autoren, Sprecher und Serien, dazu die angefangenen Bücher. "
                   "Mit include_catalogue auch Genres und Schlagwörter aus dem Audible-Katalog.",
                   {**_TOP, "include_catalogue": {"type": "boolean", "default": False}}),
    "series_gaps": _spec("Angefangene Serien mit einem erschienenen Band, der in der Bibliothek fehlt. Serien ohne ungehörten Band im Bestand zuerst."),
    "binge_ready": _spec("Angefangene Serien mit mehreren vorhandenen, noch nicht fertig gehörten Bänden.",
                         {"binge_unheard": {"type": "integer", "description": "Mindestzahl solcher Bände (Standard 4)"}}),
    "stalled_report": _spec("Liegengebliebene Bücher (kaum begonnen oder pausiert, auch kurz vor Schluss) und fertig gehörte Serien, die auf einen Band warten.", _STALL),
    "start_next": _spec("Noch nicht begonnene Serien im Bestand von Autoren, die der Benutzer schon gern hört. Vollständige Serien zuerst.", _TOP),
    "list_users": _spec("Konten auflisten: id, Name, Rolle und verknüpftes Audiobookshelf-Konto. Keine Passwörter oder Schlüssel.",
                        {"query": {"type": "string"}}, admin=True),
    "user_listening": _spec("Hördaten eines ausdrücklich genannten Mitglieds (user oder user_id aus list_users): Fortschritt, Sitzungen, Hörstunden, "
                            "Bewertungen, Wiedergabeliste, Serienlücken, liegengebliebene Bücher und Geschmack. Gilt nur für diese Anfrage; "
                            "die persönlichen Werkzeuge bleiben beim angemeldeten Konto.",
                            {"user": {"type": "string"}, "user_id": {"type": "integer"},
                             "include": {"type": "array", "items": {"type": "string", "enum": list(PARTS)}}, **_STATUS, **_PAGE, **_STALL, **_TOP},
                            admin=True),
    "listening_overview": _spec("Höraktivität aller Benutzer. Pflicht: scope=all. Ohne scope keine Gesamtauswertung. Nicht als Eingabe für persönliche Empfehlungen verwenden. Nur Administratoren, nur lesen.",
                                {"scope": {"type": "string", "enum": ["all"], "description": "Pflicht: all. Ohne diese Angabe kein Gesamtbericht."}},
                                admin=True),
    "open_reports": _spec("Probleme, die Mitglieder an Büchern gemeldet haben (Grund, Notiz, Hörposition in Sekunden, wer). "
                          "Standard die offenen, mit state=closed die abgeschlossenen.",
                          {"state": {"type": "string", "enum": ["open", "closed"], "default": "open"}, "limit": {"type": "integer"}}, admin=True),
}

HANDLERS = {"server_info": server_info, "search_library": search_library, "get_item": get_item, "series_detail": series_detail,
            "my_progress": my_progress, "my_sessions": my_sessions, "my_stats": my_stats, "reading_queue": reading_queue,
            "my_ratings": my_ratings, "check_owned": check_owned, "taste": taste, "series_gaps": series_gaps, "binge_ready": binge_ready,
            "stalled_report": stalled_report, "start_next": start_next, "list_users": list_users, "user_listening": user_listening,
            "listening_overview": listening_overview, "open_reports": open_reports}


def call(name: str, args: dict, user: dict, load) -> dict:
    return HANDLERS[name](args, subject(user.get("id")), load)
