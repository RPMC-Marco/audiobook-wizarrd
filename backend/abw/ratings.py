"""Bewertungen gehörter Bücher, 1 bis 5 Sterne.

Bewerten lässt sich jedes Buch, das der Benutzer fertig gehört hat. «Nicht bewerten» speichert eine Zeile ohne Sterne,
damit das Buch nicht mehr unter «Offen» erscheint. Die Sterne fliessen in «Für dich» ein (siehe `foryou`).
Den Sprecher bewertet man auf Wunsch getrennt (`narrator_stars`): Die Statistik der Sprecher und der Sprecher-Zuschlag
in «Für dich» nehmen dann diese Sterne statt der Sterne für die Geschichte.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import audible, db, tags

BOOK_COLS = ("b.id, b.asin, b.lang, b.title, b.author, b.narrator, b.sequence, b.seq, b.cover_url, b.abs_item_id,"
             " b.edition_id, e.series_id, e.name series")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _book(r) -> dict:
    d = dict(r)
    d["cover"] = f"/api/cover/{d['abs_item_id']}" if d.get("abs_item_id") else d.get("cover_url")
    return d


def stars_of(user_id: int) -> dict[int, int]:
    """Sterne je Buch (nur bewertete, ohne «nicht bewerten»)."""
    return {r["book_id"]: r["stars"] for r in db.conn().execute(
        "SELECT book_id, stars FROM rating WHERE user_id=? AND stars IS NOT NULL", (user_id,))}


COUNT_DAYS = 30  # das Abzeichen zählt nur kürzlich gehörte Bücher; ältere bleiben unter «Offen»


def open_count(user_id: int) -> int:
    """Unbewertete Bücher, die in den letzten COUNT_DAYS Tagen fertig gehört wurden. Ein alter Rückstand (hunderte Bücher
    aus der Zeit vor ABW) hielte das Abzeichen sonst dauerhaft auf «99+» (GitHub #36)."""
    since = (datetime.now(timezone.utc) - timedelta(days=COUNT_DAYS)).isoformat()
    return db.conn().execute(
        "SELECT COUNT(*) FROM user_progress p WHERE p.user_id=? AND p.finished=1 AND p.updated>=?"
        " AND NOT EXISTS (SELECT 1 FROM rating r WHERE r.user_id=p.user_id AND r.book_id=p.book_id)", (user_id, since)).fetchone()[0]


def open_list(user_id: int) -> list[dict]:
    """Fertig gehörte, noch nicht bewertete Bücher, nach Serie gruppiert; zuletzt gehörte Serie zuerst."""
    rows = db.conn().execute(
        f"SELECT {BOOK_COLS}, p.updated finished_at FROM user_progress p JOIN book b ON b.id=p.book_id"
        " LEFT JOIN edition e ON e.id=b.edition_id WHERE p.user_id=? AND p.finished=1"
        " AND NOT EXISTS (SELECT 1 FROM rating r WHERE r.user_id=p.user_id AND r.book_id=p.book_id)"
        " ORDER BY p.updated DESC", (user_id,)).fetchall()
    groups: dict = {}
    for r in rows:
        key = f"e{r['edition_id']}" if r["edition_id"] else f"b{r['id']}"
        g = groups.setdefault(key, {"key": key, "edition_id": r["edition_id"], "series_id": r["series_id"], "series": r["series"],
                                    "last": r["finished_at"], "books": []})
        g["books"].append(_book(r))
    for g in groups.values():
        g["books"].sort(key=lambda b: (db.order_seq(b.get("sequence"), b["seq"]) is None,
                                       db.order_seq(b.get("sequence"), b["seq"]) or 0, b["title"]))
    return list(groups.values())


def mine(user_id: int) -> list[dict]:
    """Alle Bewertungen des Benutzers, auch «nicht bewerten» (stars = None)."""
    rows = db.conn().execute(
        f"SELECT {BOOK_COLS}, r.stars, r.narrator_stars, r.updated rated_at FROM rating r JOIN book b ON b.id=r.book_id"
        " LEFT JOIN edition e ON e.id=b.edition_id WHERE r.user_id=? ORDER BY r.stars IS NULL, r.stars DESC, r.updated DESC",
        (user_id,)).fetchall()
    return [_book(r) for r in rows]


def _check(stars: int | None) -> None:
    if stars is not None and not 1 <= stars <= 5:
        raise ValueError("Sterne müssen zwischen 1 und 5 liegen")


KEEP = object()  # Sprecherwertung unverändert lassen


def set_rating(user_id: int, book_id: int, stars: int | None, narrator=KEEP) -> None:
    """Bewerten oder mit stars=None als «nicht bewerten» markieren. Nur fertig gehörte Bücher.
    narrator: Sterne für den Sprecher, None = keine; ohne Angabe bleibt eine frühere Sprecherwertung."""
    _check(stars)
    if narrator is not KEEP:
        _check(narrator)
    c = db.conn()
    if not c.execute("SELECT 1 FROM user_progress WHERE user_id=? AND book_id=? AND finished=1", (user_id, book_id)).fetchone():
        raise LookupError("Dieses Buch hast du nicht fertig gehört")
    keep = narrator is KEEP
    c.execute("INSERT INTO rating(user_id, book_id, stars, narrator_stars, updated) VALUES(?,?,?,?,?)"
              " ON CONFLICT(user_id, book_id) DO UPDATE SET stars=excluded.stars, updated=excluded.updated,"
              " narrator_stars=CASE WHEN ? THEN rating.narrator_stars ELSE excluded.narrator_stars END",
              (user_id, book_id, stars, None if keep else narrator, _now(), keep))


def narrator_stars_of(user_id: int) -> dict[int, int]:
    """Sprechersterne je Buch (nur Bücher, deren Sprecher eigens bewertet ist)."""
    return {r["book_id"]: r["narrator_stars"] for r in db.conn().execute(
        "SELECT book_id, narrator_stars FROM rating WHERE user_id=? AND narrator_stars IS NOT NULL", (user_id,))}


def set_series(user_id: int, edition_id: int, stars: int | None) -> int:
    """Alle offenen, fertig gehörten Bände einer Fassung gleich bewerten. Liefert die Anzahl."""
    _check(stars)
    c = db.conn()
    ids = [r[0] for r in c.execute(
        "SELECT b.id FROM user_progress p JOIN book b ON b.id=p.book_id WHERE p.user_id=? AND p.finished=1 AND b.edition_id=?"
        " AND NOT EXISTS (SELECT 1 FROM rating r WHERE r.user_id=p.user_id AND r.book_id=p.book_id)", (user_id, edition_id))]
    now = _now()
    c.executemany("INSERT OR REPLACE INTO rating(user_id, book_id, stars, updated) VALUES(?,?,?,?)", [(user_id, i, stars, now) for i in ids])
    return len(ids)


def clear(user_id: int, book_id: int) -> None:
    """Bewertung zurücknehmen: das Buch erscheint wieder unter «Offen»."""
    db.conn().execute("DELETE FROM rating WHERE user_id=? AND book_id=?", (user_id, book_id))


SERIES_SHARE = 0.7  # so viele Bände einer Serie müssen ein Tag tragen, damit die Serie darunter erscheint


def top_by_tag(user_id: int) -> list[dict]:
    """Meine Topliste je Tag: bewertete Serien und Einzelbücher je Tag, beste zuerst. Tags aus Audible (Titel, Kategorie,
    Beschreibung) und Goodreads. Eine Serie steht unter einem Tag, wenn mindestens 70 % ihrer Bände im Bestand (mit
    bekannten Tags) es tragen; ihre Sterne sind der Schnitt der bewerteten Bände."""
    books = [b for b in mine(user_id) if b["stars"]]
    series_books: dict[int, list] = defaultdict(list)
    eids = sorted({b["edition_id"] for b in books if b["edition_id"]})
    c = db.conn()
    for i in range(0, len(eids), 500):
        part = eids[i:i + 500]
        for r in c.execute(f"SELECT id, edition_id, lang, asin, title, seq, cover_url, abs_item_id FROM book WHERE edition_id IN ({','.join('?' * len(part))})", part):
            series_books[r["edition_id"]].append(r)
    by_lang = defaultdict(set)
    for b in books:
        if b["asin"] and audible.ASIN_OK.match(b["asin"]):
            by_lang[b["lang"]].add(b["asin"])
    for rows in series_books.values():
        for r in rows:
            if r["asin"] and audible.ASIN_OK.match(r["asin"]):
                by_lang[r["lang"]].add(r["asin"])
    found: dict[tuple[str, str], set[str]] = {}
    for lang, asins in by_lang.items():
        for a, t in tags.of_books(lang, sorted(asins)).items():
            found[(lang, a)] = t
    entries = []  # (Tags, Eintrag)
    singles = [b for b in books if not b["edition_id"]]
    for b in singles:
        entries.append((found.get((b["lang"], b["asin"]), set()), {"kind": "book", "stars_list": [b["stars"]], **b}))
    rated_by_edition: dict[int, list] = defaultdict(list)
    for b in books:
        if b["edition_id"]:
            rated_by_edition[b["edition_id"]].append(b)
    for eid, rated in rated_by_edition.items():
        rated.sort(key=lambda b: (db.order_seq(b.get("sequence"), b["seq"]) is None,
                                  db.order_seq(b.get("sequence"), b["seq"]) or 0))
        known = [found[(r["lang"], r["asin"])] for r in series_books.get(eid, []) if found.get((r["lang"], r["asin"]))]
        if not known:  # Bände ohne ASIN: dann zählen die bewerteten
            known = [found[(b["lang"], b["asin"])] for b in rated if found.get((b["lang"], b["asin"]))]
        share: dict[str, int] = defaultdict(int)
        for t in known:
            for x in t:
                share[x] += 1
        series_tags = {x for x, n in share.items() if n >= SERIES_SHARE * len(known)}
        stars = [b["stars"] for b in rated]
        first = rated[0]
        entries.append((series_tags, {"kind": "series", "id": f"e{eid}", "edition_id": eid, "series_id": first["series_id"],
                                      "title": first["series"] or first["title"], "series": first["series"], "author": first["author"],
                                      "cover": first["cover"], "lang": first["lang"], "rated": len(rated),
                                      "volumes": len(series_books.get(eid, [])) or len(rated),
                                      "stars": round(sum(stars) / len(stars), 2), "stars_list": stars,
                                      "rated_at": max(b["rated_at"] for b in rated)}))
    out: dict[str, list[dict]] = defaultdict(list)
    for tg, e in entries:
        for t in tg:
            out[t].append(e)

    def group(t: str, lst: list[dict], generic: bool) -> dict:
        lst.sort(key=lambda e: (-e["stars"], -len(e["stars_list"]), e["rated_at"]))
        stars = [s for e in lst for s in e["stars_list"]]
        return {"tag": t, "generic": generic, "count": len(lst), "series": sum(e["kind"] == "series" for e in lst),
                "books": sum(len(e["stars_list"]) for e in lst), "average": round(sum(stars) / len(stars), 2),
                "entries": [{k: v for k, v in e.items() if k != "stars_list"} for e in lst]}
    res = [group(t, lst, t in tags.GENERIC) for t, lst in out.items()]
    # Unterarten vor den allgemeinen Tags, dann nach Anzahl
    res.sort(key=lambda r: (r["generic"], -r["count"], -r["average"]))
    untagged = [e for tg, e in entries if not tg]
    if untagged:
        res.append(group("Ohne Tag", untagged, True))
    return res


def by_book(user_id: int | None) -> dict[int, dict]:
    """Je Buch: meine Sterne (oder «nicht bewerten») und die Sterne der anderen Benutzer, für die Serienansicht."""
    out: dict[int, dict] = {}
    for r in db.conn().execute("SELECT r.book_id, r.user_id, r.stars, r.narrator_stars, u.name FROM rating r JOIN user u ON u.id=r.user_id ORDER BY u.name"):
        d = out.setdefault(r["book_id"], {"mine": None, "skipped": False, "others": [], "narrator": None})
        if r["user_id"] == user_id:
            d["mine"], d["skipped"], d["narrator"] = r["stars"], r["stars"] is None, r["narrator_stars"]
        elif r["stars"]:
            d["others"].append({"name": r["name"], "stars": r["stars"]})
    return out


def summary(stars: list[int], mine: list[int]) -> dict | None:
    """Schnitt aller Bewertungen und meiner, für die Serienkarte."""
    if not stars:
        return None
    return {"avg": round(sum(stars) / len(stars), 1), "count": len(stars), "mine": round(sum(mine) / len(mine), 1) if mine else None}


def stats(user_id: int, everyone: bool = False, hide: set[int] = frozenset()) -> dict:
    """Statistik: Verteilung der Sterne, beste Autoren, Sprecher und Serien (mindestens zwei bewertete Bücher). `hide`:
    Bücher aus Bibliotheken, die der Benutzer nicht sieht (zählen auch bei «alle» nicht)."""
    from . import abs as abs_mod
    c = db.conn()
    where, args = ("", ()) if everyone else (" AND r.user_id=?", (user_id,))
    rows = c.execute(
        "SELECT b.id, r.stars, r.narrator_stars, b.author, b.narrator, e.series_id, e.name series FROM rating r JOIN book b ON b.id=r.book_id"
        f" LEFT JOIN edition e ON e.id=b.edition_id WHERE 1=1{where}", args).fetchall()
    rows = [r for r in rows if r["id"] not in hide]
    rated = [r for r in rows if r["stars"]]
    dist = {n: sum(1 for r in rated if r["stars"] == n) for n in range(1, 6)}

    def best(key_of, min_n: int = 2, limit: int = 10, stars_of=lambda r: r["stars"]) -> list[dict]:
        acc: dict[str, list] = defaultdict(list)
        extra: dict[str, int | None] = {}
        for r in rows:
            if not stars_of(r):
                continue
            for k, x in key_of(r):
                acc[k].append(stars_of(r))
                extra[k] = x
        res = [{"name": k, "avg": round(sum(v) / len(v), 2), "count": len(v), "id": extra[k]} for k, v in acc.items() if len(v) >= min_n]
        res.sort(key=lambda d: (-d["avg"], -d["count"]))
        return res[:limit]

    split = lambda t: [n.strip() for n in (t or "").replace(";", ",").split(",") if n.strip()]  # noqa: E731
    return {
        "rated": len(rated), "skipped": len(rows) - len(rated), "open": open_count(user_id) if not everyone else None,
        "average": round(sum(r["stars"] for r in rated) / len(rated), 2) if rated else None, "distribution": dist,
        "authors": best(lambda r: [(abs_mod.primary_author(r["author"]), None)] if r["author"] else []),
        # Sprecher: eigene Sprechersterne, wo vergeben, sonst die Sterne des Buchs
        "narrators": best(lambda r: [(n, None) for n in split(r["narrator"])], stars_of=lambda r: r["narrator_stars"] or r["stars"]),
        "narrators_rated": sum(1 for r in rows if r["narrator_stars"]),
        "series": best(lambda r: [(r["series"], r["series_id"])] if r["series_id"] else []),
    }


def remind_finished(c, user_id: int, before: set[int]) -> int:
    """Nach dem Abgleich: Meldung «Wie war …?» für Bücher, die der Benutzer seit dem letzten Abgleich fertig gehört hat
   . Nicht beim ersten Abgleich eines Kontos und nur, wenn das Fertighören höchstens zwei Tage her ist."""
    from datetime import timedelta
    from . import notifications
    if not before:
        return 0
    since = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    rows = c.execute(
        f"SELECT {BOOK_COLS} FROM user_progress p JOIN book b ON b.id=p.book_id LEFT JOIN edition e ON e.id=b.edition_id"
        " WHERE p.user_id=? AND p.finished=1 AND p.updated>=?"
        " AND NOT EXISTS (SELECT 1 FROM rating r WHERE r.user_id=p.user_id AND r.book_id=p.book_id)", (user_id, since)).fetchall()
    n = 0
    for r in rows:
        if r["id"] in before:
            continue
        name = f"{r['series']}, Band {r['sequence']}: {r['title']}" if r["series"] and r["sequence"] else r["title"]
        n += notifications.emit("rate", "Wie war es?", f"{name}. Jetzt mit Sternen bewerten.", f"/bewertungen?buch={r['id']}",
                                f"rate:{r['id']}", _book(r)["cover"], users=(user_id,))
    return n
