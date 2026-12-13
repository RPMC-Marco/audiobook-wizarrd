"""Download-Adressen gespeicherter Treffer in der Datenbank, ohne API-Schlüssel.

Die Trefferliste eines Buches (book_result) bleibt Tage stehen, die Roh-Treffer im Speicher nur eine Stunde und nicht über
einen Neustart. Eine neue Suche findet ältere Treffer nicht immer wieder: AudioBookBay liefert je Suchbegriff nur die
neuesten Beiträge. Darum liegen die Adressen der gezeigten Treffer hier, KEEP_DAYS lang.

Schlüssel kommen nie in die Tabelle: Bei Prowlarr fällt der Parameter apikey weg (der Abruf schickt den Schlüssel im
Kopf X-Api-Key), bei Newznab-Indexern steht ein Platzhalter, den load() mit dem heute eingetragenen Schlüssel füllt.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from . import config, db

KEEP_DAYS = 30
KEY = "{abw-key}"
FIELDS = ("guid", "downloadUrl", "magnetUrl", "newznab", "title", "indexer", "indexerId", "protocol", "size")
_APIKEY = re.compile(r"(?i)([?&])apikey=[^&#]*&?")


def kind(source: str | None) -> str | None:
    """Speicherart zur Quelle eines Treffers: usenet oder torrent (AudioBookBay und EPUB-Torrents)."""
    return {"usenet": "usenet", None: "usenet", "": "usenet", "audiobookbay": "torrent", "torrent": "torrent"}.get(source)


def _newznab_key(url: str | None) -> str:
    return next((ix["key"] for ix in config.NEWZNAB_INDEXERS if ix["url"] == url), "") if url else ""


def _secrets() -> list[str]:
    return [s for s in [config.secret("PROWLARR_API_KEY"), *(ix["key"] for ix in config.NEWZNAB_INDEXERS)] if s and len(s) >= 6]


def clean(raw: dict) -> str | None:
    """Roh-Treffer ohne Schlüssel als JSON; None, wenn sich ein Schlüssel nicht sicher entfernen lässt."""
    out = {k: raw[k] for k in FIELDS if raw.get(k) is not None}
    nz_key = _newznab_key(raw.get("newznab"))
    for k in ("downloadUrl", "magnetUrl"):
        u = out.get(k)
        if not isinstance(u, str) or u.startswith("magnet:"):
            continue
        if raw.get("newznab"):
            if nz_key:
                u = u.replace(nz_key, KEY)
        else:
            u = _APIKEY.sub(lambda m: m.group(1), u).rstrip("?&")
        out[k] = u
    text = json.dumps(out)
    return None if any(s in text for s in _secrets()) else text


def save(source: str | None, raws: list[dict]) -> None:
    """Adressen merken (ersetzt ältere Einträge derselben guid) und abgelaufene löschen."""
    k = kind(source)
    if not k:
        return
    now = datetime.now(timezone.utc)
    rows = [(k, r["guid"], now.isoformat(), text) for r in raws if r and r.get("guid") and (text := clean(r))]
    c = db.conn()
    if rows:
        c.executemany("INSERT OR REPLACE INTO release_link(kind, guid, saved, data) VALUES(?,?,?,?)", rows)
    c.execute("DELETE FROM release_link WHERE saved < ?", ((now - timedelta(days=KEEP_DAYS)).isoformat(),))


def save_results(results: list[dict]) -> None:
    """Adressen der Treffer einer Suche merken, deren Roh-Treffer gerade im Speicher liegen."""
    from . import torrent, usenet
    for source in {r.get("source") or "usenet" for r in results}:
        mod = {"usenet": usenet, "torrent": torrent}.get(kind(source))
        if mod:
            save(source, [mod._releases[r["guid"]][1] for r in results
                          if (r.get("source") or "usenet") == source and r.get("guid") in mod._releases])


def load(source: str | None, guid: str) -> dict | None:
    """Gespeicherter Roh-Treffer mit dem heutigen Schlüssel; None, wenn unbekannt, abgelaufen oder der Indexer fehlt."""
    k = kind(source)
    if not k or not guid:
        return None
    since = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    row = db.conn().execute("SELECT data FROM release_link WHERE kind=? AND guid=? AND saved >= ?", (k, guid, since)).fetchone()
    if not row:
        return None
    raw = json.loads(row["data"])
    if raw.get("newznab"):
        key = _newznab_key(raw["newznab"])
        for f in ("downloadUrl", "magnetUrl"):
            if KEY in (raw.get(f) or ""):
                if not key:
                    return None  # Indexer ausgetragen oder ohne Schlüssel
                raw[f] = raw[f].replace(KEY, key)
    return raw
