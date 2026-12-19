"""Neue Releases der Indexer gegen offene Wünsche: Statt jeden fehlenden Band oft zu suchen, liest ABW alle 30 Minuten
die neuesten Einträge der Hörbuch-Kategorien (eine Abfrage je Indexer, ohne Suchbegriff) und bewertet die neuen
gegen die fehlenden Bände. Torrent-Indexer liefern ohne Suchbegriff kaum etwas (19.12. geprüft: 0, 0 und 6 Einträge),
Usenet-Indexer die letzten 100.

Betriebsart (Einstellung `rss_mode`): «log» (Standard) protokolliert nur in `rss_hit`, was passen würde. «on» zieht
einen Band mit sicherem Treffer in der automatischen Suche nach vorn; geladen wird dann über die normale Suche mit allen
ihren Prüfungen (gesperrte und verworfene Treffer, Sammelbände, Doppel). «off» liest nichts.
"""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import httpx

from . import config, db, newznab, scoring

KEEP_DAYS = 60
CATEGORIES = [3030]
MIN_COVER = 0.6  # Anteil der Titelwörter des Bandes, der im Releasenamen stehen muss, bevor er bewertet wird


def mode() -> str:
    v = db.stored("rss_mode")
    return v if v in ("off", "log", "on") else "log"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def latest() -> tuple[list[dict], list[str]]:
    """Neueste Einträge je Indexer (Prowlarr einzeln je Indexer, dazu direkte Newznab-Indexer), Format wie die Suche."""
    rows, errors = [], []
    ids = [("usenet", i) for i in config.USENET_INDEXER_IDS] + [("audiobookbay", i) for i in config.TORRENT_INDEXER_IDS]
    if ids:
        with httpx.Client(timeout=90, headers={"X-Api-Key": config.secret("PROWLARR_API_KEY")}) as http:
            for source, i in ids:
                try:
                    r = http.get(config.PROWLARR_URL + "/api/v1/search",
                                 params={"query": "", "indexerIds": [i], "categories": CATEGORIES, "type": "search", "limit": 100})
                    r.raise_for_status()
                    rows += [{**x, "_source": source} for x in r.json() if x.get("guid")]
                except Exception as exc:
                    errors.append(f"Indexer {i}: {type(exc).__name__}")
    for ix in config.NEWZNAB_INDEXERS:
        try:
            rows += [{**x, "_source": "usenet"} for x in newznab.search(ix, "", ix["cats"] or CATEGORIES)]
        except Exception as exc:
            errors.append(f"{ix['name']}: {type(exc).__name__}")
    return rows, errors


VOLUME_WORDS = {"buch", "band", "book", "folge", "teil", "volume", "vol", "tome", "livre", "episode", "part"}


def _keys(b) -> tuple[set[str], set[str], set[str]]:
    """Titelwörter (ohne Bandwörter), Nachnamen aller Genannten und Wörter des Seriennamens eines Bandes."""
    title = scoring.significant(re.split(r"[:(]| - ", b["title"])[0]) - VOLUME_WORDS
    names = {w[-1] for a in (b["author"] or "").split(",") if (w := scoring.words(a))}
    return title, names, scoring.significant(b["series"] or "") - VOLUME_WORDS


def _candidates() -> tuple[dict[str, list[dict]], dict[int, dict]]:
    """Fehlende Bände, die die automatische Suche sucht, nach Nachnamen aller Autoren und nach Wörtern der Serie
    (Hörspiele wie «Die drei ???» nennen die Folgenautoren nicht, bei Übersetzungen steht der Übersetzer vorn)."""
    from . import search
    c = db.conn()
    ids = [r["id"] for r in c.execute(search.CANDIDATES, {"today": date.today().isoformat()})]
    by_name: dict[str, list[dict]] = defaultdict(list)
    books: dict[int, dict] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for b in c.execute(f"SELECT b.id, b.title, b.author, e.name series FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
                           f" WHERE b.id IN ({','.join('?' * len(part))})", part):
            title, names, series = _keys(b)
            if not title:
                continue
            entry = books[b["id"]] = {"id": b["id"], "title": title, "names": names, "series": series}
            for k in names | series:
                by_name[k].append(entry)
    return by_name, books


def matches(entry: dict, have: set[str]) -> bool:
    """Vorfilter: Titel des Bandes weitgehend im Releasenamen, dazu ein Nachname oder der Serienname."""
    if scoring.coverage(entry["title"], have) < MIN_COVER:
        return False
    return bool(entry["names"] & have) or bool(entry["series"]) and scoring.coverage(entry["series"], have) >= 0.8


def run(progress=lambda msg: None) -> str:
    m = mode()
    if m == "off":
        return "RSS-Abgleich ist ausgeschaltet"
    rows, errors = latest()
    c = db.conn()
    fresh = [r for r in rows if not c.execute("SELECT 1 FROM rss_seen WHERE guid=?", (r["guid"],)).fetchone()]
    now = _now()
    c.executemany("INSERT OR IGNORE INTO rss_seen(guid, at) VALUES(?,?)", [(r["guid"], now) for r in fresh])
    c.execute("DELETE FROM rss_seen WHERE at < ?", ((datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat(),))
    c.execute("DELETE FROM rss_hit WHERE at < ?", ((datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat(),))
    if not fresh:
        return f"{len(rows)} Einträge gelesen, keine neuen" + (f" ({'; '.join(errors[:3])})" if errors else "")
    from . import search, tasks, usenet, torrent
    by_name, _ = _candidates()
    sure = unsure = 0
    for r in fresh:
        have = set(scoring.words(r["title"]))
        cands = [b for w in have for b in by_name.get(w, ()) if matches(b, have)]
        if not cands:
            continue
        (usenet if r["_source"] == "usenet" else torrent).remember(r)
        release = {"guid": r["guid"], "source": r["_source"], "title": r["title"], "indexer": r.get("indexer"), "size": r.get("size"),
                   "age_days": r.get("age"), "grabs": r.get("grabs"), "info_url": r.get("infoUrl")}
        if r["_source"] != "usenet":
            release["seeders"] = r.get("seeders")  # nur bei Torrents; ohne Wert zählt die Bewertung «keine Seeder»
        for b in {x["id"]: x for x in cands}.values():
            try:
                book, siblings = search.book_ctx(b["id"])
            except LookupError:
                continue
            s = scoring.score(book, release, siblings)
            if s["verdict"] not in ("sicher", "unsicher"):
                continue
            blocked = release["guid"] in search.rejected_reasons(b["id"]) or release["guid"] in search.hidden(b["id"])
            action = "log"
            if s["verdict"] == "sicher" and not blocked:
                sure += 1
                if m == "on":
                    c.execute("INSERT INTO book_search(book_id, attempts, next_search) VALUES(?, 0, ?)"
                              " ON CONFLICT(book_id) DO UPDATE SET next_search=excluded.next_search", (b["id"], now))
                    action = "queued"
            else:
                unsure += 1
            c.execute("INSERT INTO rss_hit(at, guid, release_title, indexer, size, book_id, score, verdict, blocked, action) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (now, release["guid"], release["title"][:300], release["indexer"], release["size"], b["id"], s["score"], s["verdict"], int(blocked), action))
    if m == "on" and sure:
        tasks.request("auto")
    return (f"{len(fresh)} neue von {len(rows)} Einträgen: {sure} sichere, {unsure} unsichere Treffer für fehlende Bände"
            + (" (nur protokolliert)" if m == "log" else "") + (f"; {'; '.join(errors[:3])}" if errors else ""))


def overview(limit: int = 50) -> dict:
    """Für die Verwaltung: Zähler der letzten 7 Tage und die letzten Treffer, mit dem späteren Download zum Abgleich."""
    c = db.conn()
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    counts = {r["verdict"]: r["n"] for r in c.execute("SELECT verdict, COUNT(*) n FROM rss_hit WHERE at>=? GROUP BY verdict", (since,))}
    rows = c.execute(
        "SELECT h.*, b.title book_title, b.sequence, e.name series, e.series_id,"
        " (SELECT d.state FROM download d WHERE d.book_id=h.book_id ORDER BY d.id DESC LIMIT 1) download_state,"
        " (SELECT d.guid=h.guid FROM download d WHERE d.book_id=h.book_id ORDER BY d.id DESC LIMIT 1) same_release"
        " FROM rss_hit h LEFT JOIN book b ON b.id=h.book_id LEFT JOIN edition e ON e.id=b.edition_id ORDER BY h.at DESC LIMIT ?", (limit,)).fetchall()
    return {"mode": mode(), "counts": counts, "seen": c.execute("SELECT COUNT(*) FROM rss_seen WHERE at>=?", (since,)).fetchone()[0],
            "items": [dict(r) for r in rows]}
