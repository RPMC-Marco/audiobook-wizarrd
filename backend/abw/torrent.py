"""Torrent-Quelle: Suche über Prowlarr (Torrent-Indexer), Download über den gewählten Torrent-Client in einen eigenen Ordner.
Die Kennung der Quelle bleibt «audiobookbay» (gespeicherte Downloads, Suchen und Reihenfolge), angezeigt wird «Torrent»."""
import base64
import hashlib
import logging
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx

from . import config

log = logging.getLogger("abw.torrent")

_releases: dict[str, tuple[float, dict]] = {}
META_TIMEOUT_MIN = 20     # ohne Metadaten gilt ein Torrent als tot
STALL_TIMEOUT_H = 12      # so lange ohne Fortschritt, dann aufgeben
TAG = re.compile(r"abw-(?:ebook-|lib-)?\d+-[0-9a-f]{8}")  # Etikett eines Downloads, gleich dem Ordnernamen
# Manche Seiten sperren die IP nach vielen Abrufen in kurzer Zeit (Massensuche über eine lange Serie: über 100 Suchen
# in einer Stunde). Die Indexer in TORRENT_PACED_IDS fragt ABW darum mit Abstand und höchstens SEARCH_PER_HOUR Mal
# pro Stunde, für alle Suchen zusammen; die übrigen ohne Wartezeit.
SEARCH_PACE_S = 5
SEARCH_PER_HOUR = 60
_pace = threading.Lock()
_asked: list[float] = []  # Zeitpunkte der gedrosselten Suchen der letzten Stunde
_locks: tuple[float, dict[int, datetime]] = (0.0, {})  # (Zeit der Abfrage, Indexer -> Ende der Sperre in Prowlarr)
_names: tuple[float, dict[int, str]] = (0.0, {})  # (Zeit der Abfrage, Indexer -> Name in Prowlarr)


def client_ready() -> bool:
    """Ist der gewählte Torrent-Client eingerichtet?"""
    from . import dlclients
    kind = dlclients.torrent_client()
    if kind in ("realdebrid", "torbox"):
        return bool(config.secret("DEBRID_API_KEY"))
    if kind == "qbittorrent":
        return bool(config.QBIT_URL and config.secret("QBIT_USERNAME") and config.QBIT_SAVE_ROOT)
    return bool(config.QBIT_URL and config.QBIT_SAVE_ROOT)  # Transmission und Deluge gehen auch ohne Benutzer


def configured() -> bool:
    return bool(config.PROWLARR_URL and config.secret("PROWLARR_API_KEY") and config.TORRENT_INDEXER_IDS and client_ready())


def _prowlarr(path: str):
    return httpx.get(config.PROWLARR_URL + path, headers={"X-Api-Key": config.secret("PROWLARR_API_KEY")}, timeout=20).raise_for_status().json()


def _slot() -> str | None:
    """Platz für eine gedrosselte Suche nehmen, im Abstand SEARCH_PACE_S. None, wenn gesucht werden darf, sonst die
    Uhrzeit, ab der wieder Platz ist."""
    with _pace:
        now = time.time()
        _asked[:] = [t for t in _asked if now - t < 3600]
        if len(_asked) >= SEARCH_PER_HOUR:
            return datetime.fromtimestamp(_asked[0] + 3600).strftime("%H:%M")
        if _asked and now - _asked[-1] < SEARCH_PACE_S:
            time.sleep(SEARCH_PACE_S - (now - _asked[-1]))
        _asked.append(time.time())
        return None


class IndexerLocked(ValueError):
    """Prowlarr lässt gerade keine Downloads vom Indexer des Treffers zu. until: Ende der Sperre, falls bekannt."""

    def __init__(self, msg: str, until: datetime | None = None):
        super().__init__(msg)
        self.until = until


def _when(end: datetime) -> str:
    end = end.astimezone()
    return end.strftime("%H:%M" if end.date() == datetime.now().date() else "%d.%m. %H:%M")


def locks() -> dict[int, datetime]:
    """Torrent-Indexer, die Prowlarr nach Fehlern gesperrt hat, mit dem Ende der Sperre. Prowlarr lässt gesperrte
    Indexer bei der Suche stillschweigend weg und beantwortet Downloads mit 429. Eine Minute zwischengespeichert;
    ist Prowlarr nicht erreichbar, gilt nichts als gesperrt."""
    global _locks
    if time.time() - _locks[0] < 60:
        return _locks[1]
    out: dict[int, datetime] = {}
    try:
        now = datetime.now(timezone.utc)
        for s in _prowlarr("/api/v1/indexerstatus"):
            if s.get("indexerId") in config.TORRENT_INDEXER_IDS and s.get("disabledTill"):
                end = datetime.fromisoformat(s["disabledTill"].replace("Z", "+00:00"))
                if end > now:
                    out[s["indexerId"]] = end
    except Exception:
        out = {}
    _locks = (time.time(), out)
    return out


def locked_until() -> str | None:
    """Ende der Sperre (als «HH:MM» oder «TT.MM. HH:MM»), wenn alle Torrent-Indexer gesperrt sind, sonst None."""
    ends = locks()
    if config.TORRENT_INDEXER_IDS and all(i in ends for i in config.TORRENT_INDEXER_IDS):
        return _when(min(ends.values()))
    return None


def name(indexer_id: int) -> str:
    """Name des Indexers in Prowlarr, eine Stunde zwischengespeichert."""
    global _names
    if time.time() - _names[0] > 3600:
        try:
            _names = (time.time(), {i["id"]: i["name"] for i in _prowlarr("/api/v1/indexer")})
        except Exception:
            _names = (time.time() - 3000, _names[1])  # in zehn Minuten erneut versuchen
    return _names[1].get(indexer_id) or f"Indexer {indexer_id}"


def search(queries: list[str], enough=None) -> tuple[list[dict], list[str]]:
    """enough(treffer) -> bool wie bei usenet.search: True beendet die Suche vor dem nächsten Suchbegriff.
    Alle Torrent-Indexer bekommen dieselben Suchbegriffe; ein sicherer Treffer irgendwo erspart weitere Abrufe."""
    found: dict[str, dict] = {}
    errors: list[str] = []
    ends = locks()
    errors += [f"{name(i)} ist in Prowlarr bis {_when(ends[i])} gesperrt" for i in config.TORRENT_INDEXER_IDS if i in ends]
    ids = [i for i in config.TORRENT_INDEXER_IDS if i not in ends]
    paced = [i for i in ids if i in config.TORRENT_PACED_IDS]
    free = [i for i in ids if i not in paced]
    # Ein langsamer Indexer (AudioBookBay braucht bei Störungen über 100 s je Anfrage) darf die Suche nicht über die
    # Wartezeit eines vorgeschalteten Proxys ziehen: nach einer Zeitüberschreitung fragt die Suche seine Gruppe nicht mehr
    with httpx.Client(timeout=45, headers={"X-Api-Key": config.secret("PROWLARR_API_KEY")}) as http:
        for q in queries[:3]:  # manche Seiten sind langsam; drei Anfragen genügen
            if enough and found and enough(list(found.values())):
                break
            groups = [free] if free else []
            if paced:
                full = _slot()
                if full:
                    errors.append(f"{', '.join(map(name, paced))}: höchstens {SEARCH_PER_HOUR} Suchen pro Stunde, wieder ab {full}")
                    paced = []
                else:
                    groups.append(paced)
            if not groups:
                break
            for group in groups:
                try:
                    r = http.get(config.PROWLARR_URL + "/api/v1/search", params={"query": q, "indexerIds": group, "categories": [3030]})
                    r.raise_for_status()
                    rows = r.json()
                except httpx.TimeoutException:
                    errors.append(f"{', '.join(map(name, group))}: keine Antwort, für diese Suche übersprungen")
                    if group is paced:
                        paced = []
                    else:
                        free = []
                    continue
                except Exception as exc:
                    errors.append(f"Torrent «{q}»: {type(exc).__name__}")
                    continue
                for raw in rows:
                    if raw.get("protocol") != "torrent" or not raw.get("guid"):
                        continue
                    _releases[raw["guid"]] = (time.time(), raw)
                    found.setdefault(raw["guid"], {
                        "guid": raw["guid"], "source": "audiobookbay", "title": raw["title"], "indexer": raw.get("indexer"),
                        "size": raw.get("size"), "age_days": raw.get("age"), "grabs": raw.get("grabs"),
                        "seeders": raw.get("seeders"), "info_url": raw.get("infoUrl"),
                    })
    for g in [g for g, (t, _) in _releases.items() if time.time() - t > 3600]:
        _releases.pop(g, None)
    return list(found.values()), errors


def remember(raw: dict) -> None:
    """Roh-Treffer aus Prowlarr merken, damit fetch die Download-Adresse findet."""
    _releases[raw["guid"]] = (time.time(), raw)


def known(guid: str) -> bool:
    return _hit(guid) is not None

def _hit(guid: str) -> tuple[float, dict] | None:
    """Roh-Treffer aus dem Speicher, sonst aus der Datenbank (gespeicherte Treffer, ohne Schlüssel)."""
    hit = _releases.get(guid)
    if not hit:
        from . import links
        raw = links.load("torrent", guid)
        if raw:
            hit = _releases[guid] = (time.time(), raw)
    return hit



def fetch(guid: str) -> dict:
    """Magnet-Link oder Torrent-Datei zum Treffer holen: {'magnet': ...} oder {'file': bytes}."""
    hit = _hit(guid)
    if not hit:
        raise LookupError("Der Treffer ist nicht mehr im Zwischenspeicher. Bitte neu suchen.")
    raw = hit[1]
    # Indexer nur mit Magnet-Links (The Pirate Bay): Prowlarr liefert kein downloadUrl, magnetUrl ist ein Link auf
    # Prowlarr, der auf den Magnet-Link weiterleitet, und der Magnet-Link selbst steht in guid
    for key in ("magnetUrl", "guid"):
        if (raw.get(key) or "").startswith("magnet:"):
            return {"magnet": raw[key]}
    link = raw.get("downloadUrl") or raw.get("magnetUrl")
    if not link:
        raise ValueError("Der Treffer hat keinen Download-Link")
    u = urlsplit(link)
    url = config.PROWLARR_URL + u.path + ("?" + u.query if u.query else "")
    r = httpx.get(url, headers={"X-Api-Key": config.secret("PROWLARR_API_KEY")}, timeout=90, follow_redirects=False)
    if r.status_code in (301, 302, 303, 307, 308):
        loc = r.headers.get("location", "")
        if loc.startswith("magnet:"):
            return {"magnet": loc}
        raise ValueError("Unerwartete Weiterleitung beim Abruf des Torrents")
    if r.status_code == 429:
        end = locks().get(raw.get("indexerId"))
        raise IndexerLocked(f"{raw.get('indexer') or 'Der Indexer'} ist in Prowlarr bis {_when(end)} gesperrt. Bitte danach erneut versuchen." if end else
                            "Prowlarr lässt gerade keine Downloads von diesem Indexer zu (zu viele Anfragen). Bitte später erneut versuchen.", end)
    r.raise_for_status()
    if not r.content.startswith(b"d"):
        raise ValueError("Die Antwort ist keine Torrent-Datei")
    return {"file": r.content}


def _bspan(data: bytes, i: int) -> int:
    """Ende des bencodierten Werts ab Position i."""
    c = data[i:i + 1]
    if c == b"i":
        return data.index(b"e", i) + 1
    if c in (b"l", b"d"):
        i += 1
        while data[i:i + 1] != b"e":
            i = _bspan(data, i)
        return i + 1
    colon = data.index(b":", i)
    return colon + 1 + int(data[i:colon])


def info_hash(item: dict) -> str | None:
    """Infohash (v1, hex klein) aus Magnet-Link oder Torrent-Datei; None, wenn er sich nicht bestimmen lässt."""
    try:
        if "magnet" in item:
            for xt in parse_qs(urlsplit(item["magnet"]).query).get("xt", []):
                h = xt.rsplit(":", 1)[-1] if xt.lower().startswith("urn:btih:") else ""
                if re.fullmatch(r"[0-9a-fA-F]{40}", h):
                    return h.lower()
                if re.fullmatch(r"[A-Za-z2-7]{32}", h):
                    return base64.b32decode(h.upper()).hex()
            return None
        data, i = item["file"], 1
        while data[i:i + 1] != b"e":  # Schlüssel und Werte des äusseren Wörterbuchs
            key_end = _bspan(data, i)
            key = data[data.index(b":", i) + 1:key_end]
            val_end = _bspan(data, key_end)
            if key == b"info":
                return hashlib.sha1(data[key_end:val_end]).hexdigest()
            i = val_end
    except (ValueError, IndexError):
        pass
    return None


def busy(markers: list[str], split: bool = True) -> bool:
    """Gehört einer dieser Ordner zu einem Download, der noch läuft oder dessen Dateien noch gebraucht werden?
    Ein aufgeteilter Sammelband bleibt für immer im Zustand «split»; split=False zählt ihn als fertig."""
    from . import db
    if not markers:
        return False
    q = ",".join("?" * len(markers))
    c = db.conn()
    more = ",'split'" if split else ""
    return bool(c.execute(f"SELECT 1 FROM download WHERE marker IN ({q}) AND state IN ('queued','downloading','arrived','verified','review'{more})", markers).fetchone()
                or c.execute(f"SELECT 1 FROM ebook_job WHERE marker IN ({q}) AND state IN ('queued','downloading','arrived')", markers).fetchone())


class Qbit:
    def __init__(self):
        self.http = httpx.Client(base_url=config.QBIT_URL, timeout=60, headers={"Referer": config.QBIT_URL})
        r = self.http.post("/api/v2/auth/login", data={"username": config.secret("QBIT_USERNAME"), "password": config.secret("QBIT_PASSWORD")})
        if r.status_code not in (200, 204) or "fail" in r.text.lower() or not self.http.cookies:  # neuere Versionen antworten leer mit 204
            raise RuntimeError("Anmeldung bei qBittorrent fehlgeschlagen")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.http.close()

    def add(self, item: dict, marker: str) -> None:
        data = {"savepath": f"{config.QBIT_SAVE_ROOT}/{marker}", "category": config.QBIT_CATEGORY, "tags": marker,
                "autoTMM": "false", "useDownloadPath": "false"}
        if "magnet" in item:
            r = self.http.post("/api/v2/torrents/add", data={**data, "urls": item["magnet"]})
        else:
            r = self.http.post("/api/v2/torrents/add", data=data, files={"torrents": ("abw.torrent", item["file"], "application/x-bittorrent")})
        failed = "fails" in r.text.lower()
        try:  # neuere Versionen antworten mit {"added_torrent_ids": [...], "failure_count": n}
            failed = int(r.json().get("failure_count", 0)) > 0
        except Exception:
            pass
        if r.status_code == 409:  # derselbe Torrent liegt schon in qBittorrent
            raise ValueError("Diesen Torrent hat qBittorrent schon, er wurde also bereits einmal geladen. Bitte einen anderen Treffer wählen.")
        if r.status_code not in (200, 202, 204) or failed:
            raise RuntimeError(f"qBittorrent hat den Torrent nicht angenommen ({r.text[:80]})")

    def by_tag(self, marker: str) -> dict | None:
        rows = self.http.get("/api/v2/torrents/info", params={"tag": marker}).raise_for_status().json()
        return rows[0] if rows else None

    def by_hash(self, h: str) -> dict | None:
        rows = self.http.get("/api/v2/torrents/info", params={"hashes": h}).raise_for_status().json()
        return rows[0] if rows else None

    def take_over(self, t: dict, marker: str) -> None:
        """Vorhandenen Torrent für einen neuen Download übernehmen: Dateien wandern in den neuen Ordner, das Etikett wechselt."""
        old = [x.strip() for x in (t.get("tags") or "").split(",") if x.strip()]
        self.http.post("/api/v2/torrents/setLocation", data={"hashes": t["hash"], "location": f"{config.QBIT_SAVE_ROOT}/{marker}"}).raise_for_status()
        if old:
            self.http.post("/api/v2/torrents/removeTags", data={"hashes": t["hash"], "tags": ",".join(old)})
            self.drop_tags([x for x in old if TAG.fullmatch(x)])
        self.http.post("/api/v2/torrents/addTags", data={"hashes": t["hash"], "tags": marker}).raise_for_status()
        if t.get("progress", 0) < 1:
            self.http.post("/api/v2/torrents/start", data={"hashes": t["hash"]})

    def stop(self, h: str) -> None:
        self.http.post("/api/v2/torrents/stop", data={"hashes": h}).raise_for_status()

    def remove(self, h: str, delete_files: bool, marker: str = "") -> None:
        self.http.post("/api/v2/torrents/delete", data={"hashes": h, "deleteFiles": "true" if delete_files else "false"}).raise_for_status()
        if marker:
            self.drop_tags([marker])

    def drop_tags(self, tags: list[str]) -> None:
        """Etiketten aus der Liste von qBittorrent löschen; am Torrent allein entfernt, blieben sie dort stehen."""
        for i in range(0, len(tags), 100):
            self.http.post("/api/v2/torrents/deleteTags", data={"tags": ",".join(tags[i:i + 100])})


def submit(guid: str, marker: str, force: bool = False) -> str:
    """force: sofort starten, auch wenn die Warteschlange von qBittorrent voll ist (für kleine E-Books)."""
    item = fetch(guid)
    from . import preflight
    preflight.on_fetch(marker, item)  # Sicherheitsprüfung, falls der Start sie angemeldet hat
    from . import dlclients
    if dlclients.torrent_client() != "qbittorrent":
        cid = dlclients.torrent().add(item, marker, force)
        if not cid:
            raise RuntimeError("Der Torrent-Client hat den Torrent nicht bestätigt")
        return cid
    h = info_hash(item)
    with Qbit() as q:
        t = q.by_hash(h) if h else None
        if t:  # schon einmal geladen (z. B. für einen verworfenen Download): übernehmen statt erneut hinzufügen
            old = [x.strip() for x in (t.get("tags") or "").split(",") if x.strip()]
            if busy(old):
                raise ValueError("Dieser Torrent gehört zu einem Download, der noch läuft oder geprüft wird")
            q.take_over(t, marker)
            return t["hash"]
        q.add(item, marker)
        for _ in range(10):
            t = q.by_tag(marker)
            if t:
                if force:
                    q.http.post("/api/v2/torrents/setForceStart", data={"hashes": t["hash"], "value": "true"})
                return t["hash"]
            time.sleep(1)
    raise RuntimeError("qBittorrent hat den Torrent nicht bestätigt")


def status(rows: list[dict]) -> dict[int, dict]:
    """Stand je Download-Zeile. Fertige Torrents werden sofort gestoppt (Entscheid: nicht weiter verteilen)."""
    from . import dlclients
    if dlclients.torrent_client() != "qbittorrent":
        return status_generic(rows, dlclients.torrent())
    out: dict[int, dict] = {}
    now = time.time()
    with Qbit() as q:
        for r in rows:
            t = q.by_tag(r["marker"])
            if not t:
                out[r["id"]] = {"state": "failed", "error": "Der Torrent ist in qBittorrent nicht mehr vorhanden"}
                continue
            age_min = (now - t.get("added_on", now)) / 60
            idle_h = (now - max(t.get("last_activity") or 0, t.get("added_on") or 0)) / 3600
            if t.get("state") == "moving":  # übernommener Torrent: Dateien wandern noch in den neuen Ordner
                out[r["id"]] = {"state": "downloading", "progress": t.get("progress", 0)}
            elif t.get("progress", 0) >= 1:
                if not config.TORRENT_SEED:
                    q.stop(t["hash"])
                out[r["id"]] = {"state": "arrived", "progress": 1.0}
            elif t.get("state") in ("metaDL", "forcedMetaDL") and age_min > META_TIMEOUT_MIN:
                q.remove(t["hash"], True, r["marker"])
                out[r["id"]] = {"state": "failed", "error": f"Tot: nach {META_TIMEOUT_MIN} Minuten keine Quelle gefunden"}
            elif t.get("state") in ("error", "missingFiles"):
                q.remove(t["hash"], True, r["marker"])
                out[r["id"]] = {"state": "failed", "error": "qBittorrent meldet einen Fehler"}
            elif idle_h > STALL_TIMEOUT_H:
                q.remove(t["hash"], True, r["marker"])
                pct = f"{int(t.get('progress', 0) * 1000) / 10:g}"  # abgerundet: 99,6 % statt «100 %»
                out[r["id"]] = {"state": "failed", "error": f"Abgebrochen: {STALL_TIMEOUT_H} Stunden ohne Fortschritt bei {pct} %"}
            else:
                out[r["id"]] = {"state": "downloading" if t.get("progress", 0) > 0 else "queued", "progress": t.get("progress", 0)}
    return out


def status_generic(rows: list[dict], client) -> dict[int, dict]:
    """Wie status(), für Transmission, Deluge und Debrid-Dienste; client_id ist deren Kennung."""
    out: dict[int, dict] = {}
    now = time.time()
    for r in rows:
        try:
            t = client.get(r["client_id"], r["marker"])
        except Exception as exc:  # noqa: BLE001 - ein Fehler bei einem Download hält die anderen nicht auf
            log.warning("Stand von %s nicht abgefragt: %s", r["marker"], exc)
            continue
        if not t:
            out[r["id"]] = {"state": "failed", "error": "Der Torrent ist im Download-Client nicht mehr vorhanden"}
            continue
        age_min = (now - t.get("added_on", now)) / 60
        idle_h = (now - max(t.get("last_activity") or 0, t.get("added_on") or 0)) / 3600
        if t["state"] == "moving":
            out[r["id"]] = {"state": "downloading", "progress": t.get("progress", 0)}
        elif t["state"] == "done":
            if not config.TORRENT_SEED:
                client.stop(r["client_id"])
            out[r["id"]] = {"state": "arrived", "progress": 1.0}
        elif t["state"] == "meta" and age_min > META_TIMEOUT_MIN:
            client.remove(r["client_id"], True)
            out[r["id"]] = {"state": "failed", "error": f"Tot: nach {META_TIMEOUT_MIN} Minuten keine Quelle gefunden"}
        elif t["state"] == "error":
            client.remove(r["client_id"], True)
            out[r["id"]] = {"state": "failed", "error": t.get("error") or "Der Download-Client meldet einen Fehler"}
        elif idle_h > STALL_TIMEOUT_H:
            client.remove(r["client_id"], True)
            pct = f"{int(t.get('progress', 0) * 1000) / 10:g}"
            out[r["id"]] = {"state": "failed", "error": f"Abgebrochen: {STALL_TIMEOUT_H} Stunden ohne Fortschritt bei {pct} %"}
        else:
            out[r["id"]] = {"state": "downloading" if t.get("progress", 0) > 0 else "queued", "progress": t.get("progress", 0)}
    return out


def seeding(marker: str) -> bool:
    """Verteilt der Download-Client diesen Torrent noch weiter (Einstellung TORRENT_SEED)? Dann gehören Torrent und Ordner
    ihm: ABW räumt erst auf, wenn der Torrent dort entfernt ist. Im Zweifel (Client nicht erreichbar) ja."""
    from . import db, dlclients
    if not config.TORRENT_SEED:
        return False
    try:
        if dlclients.torrent_client() != "qbittorrent":
            c = db.conn()
            row = c.execute("SELECT client_id FROM download WHERE marker=? AND source='audiobookbay'", (marker,)).fetchone() or \
                c.execute("SELECT client_id FROM ebook_job WHERE marker=?", (marker,)).fetchone()
            return bool(row and row["client_id"] and dlclients.torrent().get(row["client_id"], marker))
        with Qbit() as q:
            return q.by_tag(marker) is not None
    except Exception:  # noqa: BLE001
        return True


def prune_tags() -> int:
    """Etiketten von ABW löschen, die an keinem Torrent mehr hängen, etwa weil der Torrent nach dem Verteilen oder von Hand
    entfernt wurde. Etiketten laufender Downloads bleiben, die aufgeteilter Sammelbände ohne Torrent nicht. Liefert die Zahl der gelöschten."""
    from . import dlclients
    if dlclients.torrent_client() != "qbittorrent" or not client_ready():
        return 0
    with Qbit() as q:
        used = {x.strip() for t in q.http.get("/api/v2/torrents/info").raise_for_status().json() for x in (t.get("tags") or "").split(",")}
        orphans = [x for x in q.http.get("/api/v2/torrents/tags").raise_for_status().json()
                   if TAG.fullmatch(x) and x not in used and not busy([x], split=False)]
        q.drop_tags(orphans)
    return len(orphans)


def forget(marker: str) -> None:
    """Torrent aus dem Download-Client austragen, Dateien bleiben liegen (das Aufräumen verschiebt sie)."""
    from . import db, dlclients
    if dlclients.torrent_client() != "qbittorrent":
        c = db.conn()
        row = c.execute("SELECT client_id FROM download WHERE marker=? AND source='audiobookbay'", (marker,)).fetchone() or \
            c.execute("SELECT client_id FROM ebook_job WHERE marker=?", (marker,)).fetchone()
        if row and row["client_id"]:
            dlclients.torrent().remove(row["client_id"], False)
        return
    with Qbit() as q:
        t = q.by_tag(marker)
        if t:
            q.remove(t["hash"], False, marker)
