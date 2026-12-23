"""Delegated Audiobookshelf playback; never return ABS paths or credentials."""
import hashlib
import logging
import re
import secrets
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import HTTPException

from . import abs as abs_mod
from . import config, db, libraries, listened

ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")


def safe_id(value: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise HTTPException(404, "Ungültige Audiobookshelf-Sitzung")
    return value


def book_item(book_id: int) -> str:
    row = db.conn().execute("SELECT abs_item_id FROM book WHERE id=? AND owned=1", (book_id,)).fetchone()
    if not row or not row["abs_item_id"]:
        raise HTTPException(404, "Hörbuch nicht im Bestand")
    return safe_id(row["abs_item_id"])


def checked_session(http: httpx.Client, session_id: str) -> dict:
    sid = safe_id(session_id)
    r = http.get(f"/api/session/{sid}")
    if r.status_code in (401, 403, 404):
        raise HTTPException(404, "Hörsitzung nicht gefunden")
    r.raise_for_status()
    session = r.json()
    me = http.get("/api/me").raise_for_status().json()
    item = session.get("libraryItemId")
    if (session.get("id") != sid or session.get("userId") != me.get("id") or
            not isinstance(item, str) or not ID.fullmatch(item) or
            not db.conn().execute("SELECT 1 FROM book WHERE abs_item_id=? AND owned=1", (item,)).fetchone()):
        raise HTTPException(404, "Hörsitzung nicht gefunden")
    return session


APP_VERSION = re.compile(r"\d{1,3}(\.\d{1,3}){1,2}")
DEVICE_TEXT = re.compile(r"[\w .()+-]{1,40}")


def device_info(headers, fallback: str) -> dict:
    """Gerät der Hörsitzung für Audiobookshelf. Die Android-App meldet ihre Version und das Gerät in Kopfzeilen
    (X-ABW-App, X-ABW-Manufacturer, X-ABW-Model); ohne sie bleibt die alte feste Kennzahl."""
    info = {"clientName": "AudioBook Wizarrd Android", "clientVersion": fallback}
    version = (headers.get("x-abw-app") or "").strip()
    if APP_VERSION.fullmatch(version):
        info["clientVersion"] = version
        for key in ("manufacturer", "model"):
            text = (headers.get(f"x-abw-{key}") or "").strip()
            if DEVICE_TEXT.fullmatch(text):
                info[key] = text
    return info


def start(user_id: int, book_id: int, headers=None) -> dict:
    item = book_item(book_id)
    with listened._client_for(user_id) as http:
        r = http.post(f"/api/items/{item}/play", json={
            "deviceInfo": device_info(headers or {}, "1"),
            "supportedMimeTypes": ["audio/mpeg", "audio/mp4", "audio/aac", "audio/ogg", "audio/flac"]})
        r.raise_for_status()
        session = r.json()
        sid = safe_id(session.get("id"))
        if session.get("libraryItemId") != item or session.get("userId") != http.get("/api/me").raise_for_status().json().get("id"):
            raise HTTPException(502, "Audiobookshelf lieferte eine fremde Sitzung")
        tracks = session.get("audioTracks") or []
        if session.get("playMethod") != 0 or not isinstance(tracks, list) or not tracks:
            try:
                http.post(f"/api/session/{sid}/close", json={}).raise_for_status()
            except httpx.HTTPError:
                logging.warning("Audiobookshelf playback session cleanup failed")
            raise HTTPException(415, "Nur direct play mit Audiotracks wird unterstützt; HLS ist nicht verfügbar")
        clean_tracks = []
        for track in tracks:
            index = track.get("index")
            if type(index) is not int or index < 0 or index > 100000:
                raise HTTPException(502, "Ungültiger Audiotrack")
            clean_tracks.append({k: track.get(k) for k in ("index", "startOffset", "duration", "mimeType")}
                                | {"url": f"/api/player/session/{sid}/track/{index}"})
        chapters = [{k: chapter[k] for k in ("id", "start", "end", "title") if k in chapter}
                    for chapter in (session.get("chapters") or [])]
        return {"id": sid, "startTime": session.get("startTime"), "currentTime": session.get("currentTime"),
                "duration": session.get("duration"), "displayTitle": session.get("displayTitle"),
                "displayAuthor": session.get("displayAuthor"), "coverUrl": f"/api/cover/{item}",
                "chapters": chapters, "audioTracks": clean_tracks}


def command(user_id: int, session_id: str, action: str, values: dict) -> None:
    with listened._client_for(user_id) as http:
        checked_session(http, session_id)
        http.post(f"/api/session/{safe_id(session_id)}/{action}", json=values).raise_for_status()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _owned(book_id: int):
    row = db.conn().execute("SELECT b.*, e.name series FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
                            " WHERE b.id=? AND b.owned=1", (book_id,)).fetchone()
    if not row or not row["abs_item_id"]:
        raise HTTPException(404, "Hörbuch nicht im Bestand")
    return row


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def info(user_id: int, book_id: int) -> dict:
    """Alles, was der Player zu einem Buch zeigt: Kapitel, Lesezeichen, Position. Kapitel kommen aus Audiobookshelf."""
    b = _owned(book_id)
    item = safe_id(b["abs_item_id"])
    with listened._client_for(user_id) as http:
        it = http.get(f"/api/items/{item}", params={"expanded": 1}).raise_for_status().json()
        pr = http.get(f"/api/me/progress/{item}")
        prog = pr.json() if pr.status_code == 200 else {}
        mine = http.get("/api/me").raise_for_status().json()
    media = it.get("media") or {}
    chapters = []
    for ch in media.get("chapters") or []:
        start, end = _num(ch.get("start")), _num(ch.get("end"))
        if start is not None and end is not None and end > start:
            chapters.append({"start": start, "end": end, "title": str(ch.get("title") or "")[:200]})
    marks = [{"time": _num(x.get("time")), "title": str(x.get("title") or "")[:200]}
             for x in mine.get("bookmarks") or [] if x.get("libraryItemId") == item and _num(x.get("time")) is not None]
    return {"book_id": b["id"], "title": b["title"], "author": b["author"], "narrator": b["narrator"],
            "series": b["series"], "sequence": b["sequence"], "cover": f"/api/cover/{item}",
            "duration": _num(media.get("duration")) or 0, "chapters": chapters,
            "bookmarks": sorted(marks, key=lambda x: x["time"]),
            "current_time": _num(prog.get("currentTime")) or 0, "finished": bool(prog.get("isFinished")),
            "updated": _num(prog.get("lastUpdate")) or 0,
            "lang": b["lang"], "ebook": bool(b["epub"])}


def add_bookmark(user_id: int, book_id: int, time: float, title: str) -> None:
    item = book_item(book_id)
    with listened._client_for(user_id) as http:
        # Ganze Sekunden: Audiobookshelf löscht ein Lesezeichen über die Zeit in der Adresse
        http.post(f"/api/me/item/{item}/bookmark", json={"time": int(time), "title": title.strip()[:200] or "Lesezeichen"}).raise_for_status()


def delete_bookmark(user_id: int, book_id: int, time: float) -> None:
    item = book_item(book_id)
    with listened._client_for(user_id) as http:
        r = http.delete(f"/api/me/item/{item}/bookmark/{int(time)}")
        if r.status_code != 404:
            r.raise_for_status()


def sessions(user_id: int, book_id: int, limit: int = 40) -> list[dict]:
    """Hörsitzungen zum Buch, neueste zuerst, mit Position am Anfang und am Ende (zum Zurückspringen).
    Kurzes Antippen ohne Hören fällt weg."""
    item = book_item(book_id)
    with listened._client_for(user_id) as http:
        data = http.get(f"/api/me/item/listening-sessions/{item}", params={"itemsPerPage": limit, "page": 0}).raise_for_status().json()
    out = []
    for s in data.get("sessions") or []:
        start, end, began, updated = (_num(s.get(k)) for k in ("startTime", "currentTime", "startedAt", "updatedAt"))
        heard = _num(s.get("timeListening")) or 0
        if start is None or end is None or began is None or (heard < 30 and abs(end - start) < 30):
            continue
        client = str((s.get("deviceInfo") or {}).get("clientName") or s.get("mediaPlayer") or "")[:80]
        out.append({"id": safe_id(str(s.get("id"))), "start": start, "end": end, "listened": round(heard),
                    "started_at": int(began), "updated_at": int(updated or began), "client": client,
                    "app": "android" in client.lower() or s.get("playMethod") == 3})
    return sorted(out, key=lambda x: -x["updated_at"])


def queue(user_id: int, book_id: int, limit: int = 20) -> list[dict]:
    """Was nach diesem Buch kommt: die weiteren nicht gehörten Bände derselben Fassung, danach als Ausblick nur die
    nächste Serie unter «Als Nächstes» (mit «next_series»). Die übrigen Serien zeigt die Wiedergabeliste.
    Gleiche Form wie die Einträge der Wiedergabeliste."""
    c = db.conn()
    b = c.execute("SELECT id, edition_id, seq, sequence FROM book WHERE id=?", (book_id,)).fetchone()
    if not b:
        return []
    done = {r[0] for r in c.execute("SELECT book_id FROM user_progress WHERE user_id=? AND finished=1", (user_id,))}
    out: list[dict] = []
    here = db.order_seq(b["sequence"], b["seq"], end=True)  # nach «1-2» geht es mit Band 3 weiter
    if b["edition_id"] is not None and here is not None:
        for r in c.execute("SELECT b.*, e.name series FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.edition_id=?"
                           f" AND b.owned=1 AND b.abs_item_id IS NOT NULL AND {db.BOOK_POS_B}>? ORDER BY {db.BOOK_ORDER_B}",
                           (b["edition_id"], here)):
            if r["id"] not in done:
                out.append({"key": f"b{r['id']}", "series": r["series"], "author": r["author"], "cover": f"/api/cover/{r['abs_item_id']}",
                            "book": {"id": r["id"], "title": r["title"], "sequence": r["sequence"], "runtime_min": r["runtime_min"],
                                     "state": "owned", "abs_item_id": r["abs_item_id"]}})
    from . import toread
    for x in toread.overview(user_id)["next"]:
        if len(out) >= limit:
            break
        nb = x["book"]
        same = b["edition_id"] is not None and x["kind"] == "edition" and \
            c.execute("SELECT 1 FROM book WHERE id=? AND edition_id=?", (nb["id"], b["edition_id"])).fetchone()
        if nb["id"] != book_id and nb["state"] == "owned" and nb["abs_item_id"] and not same and nb["id"] not in done:
            out.append({**x, "next_series": True})
            break
    return out[:limit]


def shelf(user_id: int, limit: int = 20) -> dict:
    """Listen für Android Auto: «Weiterhören» (angefangene Bücher im Bestand, zuletzt gehörtes zuerst) und «Als Nächstes»
    (nächster Band je Serie aus der aktuellen Wiedergabeliste). Nur Bücher aus Bibliotheken, die der Benutzer sieht."""
    from . import api, toread
    c = db.conn()
    hidden = api.hidden_for(user_id)[1]

    def row(b, progress: float | None) -> dict:
        left = round((b["runtime_min"] or 0) * (1 - (progress or 0)))
        return {"book_id": b["id"], "title": b["title"], "author": abs_mod.primary_author(b["author"]) if b["author"] else "",
                "series": b["series"], "sequence": b["sequence"], "cover": f"/api/cover/{b['abs_item_id']}",
                "progress": progress or 0, "min_left": left}
    started = [row(r, r["heard"]) for r in c.execute(
        "SELECT b.*, e.name series, up.progress heard FROM user_progress up JOIN book b ON b.id=up.book_id LEFT JOIN edition e ON e.id=b.edition_id"
        " WHERE up.user_id=? AND up.finished=0 AND up.progress>0 AND b.owned=1 AND b.abs_item_id IS NOT NULL"
        " ORDER BY up.updated DESC LIMIT ?", (user_id, limit * 2)) if r["id"] not in hidden][:limit]
    seen = {x["book_id"] for x in started}
    nxt = []
    for x in toread.overview(user_id)["next"]:
        nb = x["book"]
        if nb["state"] != "owned" or not nb["abs_item_id"] or nb["id"] in seen or nb["id"] in hidden:
            continue
        b = c.execute("SELECT b.*, e.name series FROM book b LEFT JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (nb["id"],)).fetchone()
        if b:
            nxt.append(row(b, nb.get("progress")))
            seen.add(b["id"])
        if len(nxt) >= limit:
            break
    return {"continue": started, "next": nxt}


def next_after(user_id: int, book_id: int) -> dict | None:
    """Nächstes Buch nach dem Buchende: der erste Eintrag von queue()."""
    q = queue(user_id, book_id, 1)
    if not q:
        return None
    nb = q[0]["book"]
    return {"book_id": nb["id"], "title": nb["title"], "cover": q[0]["cover"]}


def refresh_finished(user_id: int, book_id: int) -> bool:
    """Stand eines Buchs sofort aus Audiobookshelf holen (statt auf den nächsten Abgleich zu warten).
    Wird es dabei fertig, reiht ABW die Serie wie beim Abgleich weiter."""
    b = _owned(book_id)
    item = safe_id(b["abs_item_id"])
    with listened._client_for(user_id) as http:
        r = http.get(f"/api/me/progress/{item}")
        prog = r.json() if r.status_code == 200 else {}
        if r.status_code not in (200, 404):
            r.raise_for_status()
    c = db.conn()
    before = c.execute("SELECT finished FROM user_progress WHERE user_id=? AND book_id=?", (user_id, book_id)).fetchone()
    done = bool(prog.get("isFinished"))
    if prog:
        c.execute("INSERT OR REPLACE INTO user_progress(user_id, book_id, progress, finished, updated) VALUES(?,?,?,?,?)",
                  (user_id, book_id, prog.get("progress"), 1 if done else 0, _now()))
    if done and not (before and before["finished"]):
        abs_mod.auto_mark(c, user_id)
        from . import toread
        toread.on_finished(c, user_id, {book_id})
    return done


def finished(user_id: int, book_id: int) -> dict:
    return {"finished": refresh_finished(user_id, book_id), "next": next_after(user_id, book_id)}


# ---------- Offline (Android-App) ----------

OFFLINE_AHEAD = 3
LOCAL_ID = re.compile(r"abw-[a-f0-9]{16,40}\Z")


def _tracks(media: dict) -> list[dict]:
    """Abspielbare Dateien in der Reihenfolge von Audiobookshelf, mit Dateikennung (ino) für den Download."""
    out = []
    for t in media.get("tracks") or []:
        url = t.get("contentUrl") or ""
        ino = str(t.get("ino") or url.rsplit("/", 1)[-1])
        if not ino.isdigit() or type(t.get("index")) is not int:
            continue
        size = (t.get("metadata") or {}).get("size")
        size = size if type(size) is int and size >= 0 else 0
        mtime = (t.get("metadata") or {}).get("mtimeMs")
        out.append({"index": t["index"], "ino": ino, "startOffset": _num(t.get("startOffset")) or 0,
                    "duration": _num(t.get("duration")) or 0, "mimeType": str(t.get("mimeType") or "audio/mpeg")[:40],
                    "size": size, "tag": f"{ino}-{size}-{int(mtime) if type(mtime) in (int, float) else 0}"})
    return out


def offline_version(row) -> str:
    """Kennung der Fassung eines Buchs für die Offline-Kopie; ändert sich, wenn Audiobookshelf andere Dateien meldet."""
    raw = f"{row['abs_item_id']}|{row['size'] or 0}|{row['num_files'] or 0}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def download(user_id: int, book_id: int) -> dict:
    """Alles, was die App für ein Buch offline braucht: Dateien mit Grösse, Kapitel, Titel und Serie."""
    b = _owned(book_id)
    item = safe_id(b["abs_item_id"])
    with listened._client_for(user_id) as http:
        it = http.get(f"/api/items/{item}", params={"expanded": 1}).raise_for_status().json()
    media = it.get("media") or {}
    tracks = _tracks(media)
    if not tracks:
        raise HTTPException(415, "Keine Audiodateien zum Herunterladen")
    chapters = [{"start": _num(ch.get("start")) or 0, "end": _num(ch.get("end")) or 0, "title": str(ch.get("title") or "")[:200]}
                for ch in media.get("chapters") or []]
    row = db.conn().execute("SELECT abs_item_id, size, num_files FROM book WHERE id=?", (b["id"],)).fetchone()
    return {"book_id": b["id"], "title": b["title"], "author": b["author"], "series": b["series"], "sequence": b["sequence"],
            "version": offline_version(row),
            "series_key": f"e{b['edition_id']}" if b["edition_id"] is not None else f"b{b['id']}",
            "cover": f"/api/cover/{item}", "duration": _num(media.get("duration")) or 0, "chapters": chapters,
            "size": sum(t["size"] for t in tracks), "ebook": bool(b["epub"]),
            "tracks": [{k: t[k] for k in ("index", "startOffset", "duration", "mimeType", "size")}
                       | {"url": f"/api/player/book/{b['id']}/file/{t['index']}"} for t in tracks]}


def file_source(user_id: int, book_id: int, index: int) -> tuple[str, str, str]:
    """Pfad der Datei in Audiobookshelf für einen Track, Typ und Kennung (ETag); der Download läuft über die eigene ABS-Sitzung."""
    item = book_item(book_id)
    with listened._client_for(user_id) as http:
        it = http.get(f"/api/items/{item}", params={"expanded": 1}).raise_for_status().json()
    for t in _tracks(it.get("media") or {}):
        if t["index"] == index:
            return f"/api/items/{item}/file/{t['ino']}", t["mimeType"], t["tag"]
    raise HTTPException(404, "Audiotrack nicht gefunden")


def offline_progress(user_id: int, book_id: int, v: dict, headers=None) -> None:
    """Offline Gehörtes nachtragen, als lokale Hörsitzung in Audiobookshelf (zählt in der Statistik).
    Audiobookshelf übernimmt die Position nur, wenn sie neuer ist als der Stand von einem anderen Gerät."""
    if not LOCAL_ID.fullmatch(v["session"]):
        raise HTTPException(400, "Ungültige Sitzungskennung")
    item = book_item(book_id)
    with listened._client_for(user_id) as http:
        it = http.get(f"/api/items/{item}", params={"expanded": 1}).raise_for_status().json()
        mine = http.get("/api/me").raise_for_status().json()
        media = it.get("media") or {}
        meta = media.get("metadata") or {}
        started = datetime.fromtimestamp(v["startedAt"] / 1000, timezone.utc)
        duration = _num(media.get("duration")) or 0
        session = {
            "id": v["session"], "userId": mine.get("id"), "libraryId": it.get("libraryId"), "libraryItemId": item,
            "bookId": media.get("id"), "episodeId": None, "mediaType": "book", "mediaMetadata": meta,
            "chapters": media.get("chapters") or [], "displayTitle": meta.get("title"), "displayAuthor": meta.get("authorName"),
            "coverPath": None, "duration": duration, "playMethod": 3, "mediaPlayer": "ABW Android",
            "deviceInfo": device_info(headers or {}, "2"),
            "date": started.strftime("%Y-%m-%d"), "dayOfWeek": started.strftime("%A"),
            "timeListening": v["timeListened"], "startTime": v["startTime"], "currentTime": v["currentTime"],
            "startedAt": v["startedAt"], "updatedAt": v["updatedAt"]}
        http.post("/api/session/local", json=session).raise_for_status()
        if v.get("finished"):
            http.patch(f"/api/me/progress/{item}", json={"isFinished": True}).raise_for_status()
    if v.get("finished"):
        refresh_finished(user_id, book_id)


def offline_plan(user_id: int, current: int | None, have: list[int] | None = None) -> dict:
    """Welche Bücher die App bereithalten soll: das aktuelle Buch und die nächsten drei Bände der Serie.
    Hat die Serie weniger, kommt der erste Band der nächsten Serie dazu (wie unter «Als Nächstes»).
    «finished» nennt von den Büchern auf dem Gerät (have) die fertig gehörten, auch von anderen Geräten,
    «versions» deren aktuelle Fassung: weicht sie ab, lädt die App das Buch neu."""
    plan = _plan(user_id, current)
    c = db.conn()
    done = {r[0] for r in c.execute("SELECT book_id FROM user_progress WHERE user_id=? AND finished=1", (user_id,))}
    ids = sorted(set(have or []))[:200]
    rows = c.execute(f"SELECT id, abs_item_id, size, num_files FROM book WHERE id IN ({','.join('?' * len(ids))}) AND owned=1",
                     ids).fetchall() if ids else []
    return plan | {"finished": sorted(done & set(ids)), "versions": {str(r["id"]): offline_version(r) for r in rows}}


def _plan(user_id: int, current: int | None) -> dict:
    c = db.conn()
    done = {r[0] for r in c.execute("SELECT book_id FROM user_progress WHERE user_id=? AND finished=1", (user_id,))}
    if current and not c.execute("SELECT 1 FROM book WHERE id=? AND owned=1 AND abs_item_id IS NOT NULL", (current,)).fetchone():
        current = None
    if current is None:
        from . import toread
        first = next((x for x in toread.overview(user_id)["next"]
                      if x["book"]["state"] == "owned" and x["book"]["abs_item_id"]), None)
        current = first["book"]["id"] if first else None
    if current is None:
        return {"current": None, "next": None, "books": [], "series": []}
    if current in done:
        nxt = next_after(user_id, current)
        if not nxt:
            return {"current": None, "next": None, "books": [], "series": []}
        current = nxt["book_id"]

    def entry(book_id: int, role: str) -> dict:
        r = c.execute("SELECT id, title, sequence, edition_id, abs_item_id FROM book WHERE id=?", (book_id,)).fetchone()
        return {"book_id": r["id"], "title": r["title"], "sequence": r["sequence"], "role": role,
                "series_key": f"e{r['edition_id']}" if r["edition_id"] is not None else f"b{r['id']}"}

    books = [entry(current, "current")]
    q = queue(user_id, current)
    same = [x for x in q if not x.get("next_series")][:OFFLINE_AHEAD]
    other = [entry(x["book"]["id"], "next_series") for x in q if x.get("next_series")][:1]
    books += [entry(x["book"]["id"], "series") for x in same]
    if len(same) < OFFLINE_AHEAD:
        books += other
    # Behalten werden Bücher der aktuellen und der nächsten Serie, auch wenn die nächste noch nicht geladen wird
    return {"current": current, "next": books[1]["book_id"] if len(books) > 1 else None, "books": books,
            "series": sorted({b["series_key"] for b in books + other})}


def rate(user_id: int, book_id: int, stars: int | None) -> None:
    """Bewertung aus dem Player, auch nachträglich aus der Warteschlange der App."""
    from . import ratings
    if not refresh_finished(user_id, book_id):
        raise HTTPException(409, "Audiobookshelf meldet das Buch noch nicht als fertig gehört")
    try:
        ratings.set_rating(user_id, book_id, stars)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---------- Geteilte Stelle ----------

SHARE_DAYS = 30
SHARE_MAX = 300
TOKEN = re.compile(r"[A-Za-z0-9_-]{16,32}\Z")


def _share_dir() -> Path:
    return config.DATA_DIR / "share-cache"


def _cleanup() -> None:
    c = db.conn()
    old = (datetime.now(timezone.utc) - timedelta(days=SHARE_DAYS)).isoformat(timespec="seconds")
    for r in c.execute("SELECT token FROM player_share WHERE created<?", (old,)).fetchall():
        (_share_dir() / f"{r['token']}.mp3").unlink(missing_ok=True)
    c.execute("DELETE FROM player_share WHERE created<?", (old,))


def share_create(user_id: int, book_id: int, start: float, seconds: int) -> dict:
    if not 5 <= seconds <= SHARE_MAX:
        raise HTTPException(400, "Zwischen 5 Sekunden und 5 Minuten wählen")
    b = _owned(book_id)
    if not b["rel_path"]:
        raise HTTPException(404, "Die Dateien des Buchs sind ABW nicht bekannt")
    _cleanup()
    token = secrets.token_urlsafe(12)
    db.conn().execute("INSERT INTO player_share(token, book_id, start, seconds, user_id, created) VALUES(?,?,?,?,?,?)",
                      (token, book_id, max(0.0, start), seconds, user_id, _now()))
    return {"token": token, "path": f"/stelle/{token}"}


def _share(token: str):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise HTTPException(404, "Stelle nicht gefunden")
    old = (datetime.now(timezone.utc) - timedelta(days=SHARE_DAYS)).isoformat(timespec="seconds")
    row = db.conn().execute("SELECT s.*, u.name sender FROM player_share s LEFT JOIN user u ON u.id=s.user_id"
                            " WHERE s.token=? AND s.created>=?", (token, old)).fetchone()
    if not row:
        raise HTTPException(404, "Diese Stelle ist abgelaufen oder gelöscht")
    return row


def share_info(token: str) -> dict:
    s = _share(token)
    b = _owned(s["book_id"])
    return {"title": b["title"], "author": b["author"], "series": b["series"], "sequence": b["sequence"],
            "cover": f"/api/cover/{b['abs_item_id']}", "start": s["start"], "seconds": s["seconds"],
            "sender": s["sender"], "created": s["created"]}


def _file_at(book, start: float) -> tuple[Path, float]:
    """Datei und Startzeit darin für eine Position im ganzen Buch (Reihenfolge der Dateien aus Audiobookshelf)."""
    with abs_mod._client() as http:
        it = http.get(f"/api/items/{safe_id(book['abs_item_id'])}", params={"expanded": 1}).raise_for_status().json()
    files = sorted((f for f in (it.get("media") or {}).get("audioFiles") or [] if not f.get("exclude")),
                   key=lambda f: f.get("index") or 0)
    folder = (libraries.root(book) / book["rel_path"]).resolve()
    offset = 0.0
    for f in files:
        dur = _num(f.get("duration")) or 0
        rel = (f.get("metadata") or {}).get("relPath") or ""
        if start < offset + dur or f is files[-1]:
            path = (folder / rel).resolve()
            if folder not in path.parents or not path.is_file():
                raise HTTPException(404, "Hördatei nicht gefunden")
            return path, max(0.0, start - offset)
        offset += dur
    raise HTTPException(404, "Hördatei nicht gefunden")


def share_audio(token: str) -> Path:
    """Ausschnitt als MP3, einmal geschnitten und zwischengespeichert. Keine Hörsitzung, kein Fortschritt."""
    s = _share(token)
    out = _share_dir() / f"{token}.mp3"
    if out.is_file():
        return out
    b = _owned(s["book_id"])
    src, local = _file_at(b, s["start"])
    return _cut(src, local, s["seconds"], out)


SAMPLE_SECONDS = 30


def _sample_start(media: dict) -> float:
    """Ab dem zweiten Kapitel, damit Verlagsansage und Titel durch sind. Kurze Kapitel (Widmung, Ansage) zählen nicht;
    ohne Kapitel ein Stück nach dem Anfang."""
    total = _num(media.get("duration")) or 0
    for ch in (media.get("chapters") or [])[1:]:
        start, end = _num(ch.get("start")), _num(ch.get("end"))
        if start is not None and end is not None and end - start >= 2 * SAMPLE_SECONDS and start >= SAMPLE_SECONDS:
            return start
    return min(600.0, total * 0.1)


def sample(book_id: int) -> Path:
    """Hörprobe aus dem eigenen Bestand, einmal geschnitten und zwischengespeichert. Wie eine geteilte Stelle ohne
    Hörsitzung und Fortschritt: im Hörverlauf erscheint nichts."""
    b = _owned(book_id)
    if not b["rel_path"]:
        raise HTTPException(404, "Die Dateien des Buchs sind ABW nicht bekannt")
    out = _share_dir() / f"probe-{book_id}-{b['size'] or 0}.mp3"
    if out.is_file():
        return out
    with abs_mod._client() as http:
        it = http.get(f"/api/items/{safe_id(b['abs_item_id'])}", params={"expanded": 1}).raise_for_status().json()
    src, local = _file_at(b, _sample_start(it.get("media") or {}))
    for old in _share_dir().glob(f"probe-{book_id}-*.mp3"):  # Buch wurde ersetzt
        old.unlink(missing_ok=True)
    return _cut(src, local, SAMPLE_SECONDS, out)


def _cut(src: Path, local: float, seconds: int, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.stem}-{secrets.token_hex(4)}.part")
    res = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{local:.2f}", "-t", str(seconds), "-i", str(src),
                          "-vn", "-ac", "1", "-b:a", "96k", "-f", "mp3", str(tmp)], capture_output=True, text=True, timeout=120)
    if res.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        logging.warning("Ausschnitt fehlgeschlagen: %s", res.stderr.strip()[-200:])
        raise HTTPException(502, "Der Ausschnitt liess sich nicht erstellen")
    tmp.replace(out)
    return out
