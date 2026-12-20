"""Notizen und Lesezeichen: Im Mitlesen hält man einen Satz mit einer eigenen Notiz und der Hörposition fest. ABW
speichert die Notiz mit dem Satz als Zitat und legt zusätzlich ein Lesezeichen in Audiobookshelf an, damit die Stelle
auch in anderen Apps auftaucht (dort gibt es nur einen kurzen Titel). Die Übersicht zeigt für alle Bücher die
Lesezeichen aus Audiobookshelf und die Notizen aus ABW, als Markdown exportierbar."""
import logging
from datetime import datetime, timezone

import httpx

from . import db, listened

log = logging.getLogger(__name__)
QUOTE_MAX = 1000
TEXT_MAX = 2000
MARK_TITLE = 200  # Audiobookshelf kürzt längere Titel


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def mark_title(text: str, quote: str) -> str:
    body = " ".join((text or quote or "").split())
    return ("📝 " + body)[:MARK_TITLE] if body else "📝"


def _item(book_id: int) -> str:
    from .player import book_item
    return book_item(book_id)


def add(user_id: int, book_id: int, time: float, quote: str = "", text: str = "") -> dict:
    quote = " ".join((quote or "").split())[:QUOTE_MAX]
    text = (text or "").strip()[:TEXT_MAX]
    if not quote and not text:
        raise ValueError("Notiz oder Zitat fehlt")
    if not isinstance(time, (int, float)) or time < 0:
        raise ValueError("Ungültige Hörposition")
    item = _item(book_id)
    mark = None
    try:
        with listened._client_for(user_id) as http:
            # Ganze Sekunden: Audiobookshelf erkennt ein Lesezeichen an der Zeit
            http.post(f"/api/me/item/{item}/bookmark", json={"time": int(time), "title": mark_title(text, quote)}).raise_for_status()
            mark = int(time)
    except (listened.NeedLogin, httpx.HTTPError, ConnectionError) as exc:
        log.info("Lesezeichen zur Notiz nicht angelegt: %s", exc)
    c = db.conn()
    nid = c.execute("INSERT INTO note(user_id, book_id, time, quote, text, created, mark_time) VALUES(?,?,?,?,?,?,?)",
                    (user_id, book_id, float(time), quote, text, _now(), mark)).lastrowid
    return {"id": nid, "bookmark": mark is not None}


def update(user_id: int, note_id: int, text: str) -> None:
    text = (text or "").strip()[:TEXT_MAX]
    c = db.conn()
    if not c.execute("UPDATE note SET text=? WHERE id=? AND user_id=?", (text, note_id, user_id)).rowcount:
        raise LookupError("Notiz nicht gefunden")


def delete(user_id: int, note_id: int) -> None:
    c = db.conn()
    n = c.execute("SELECT * FROM note WHERE id=? AND user_id=?", (note_id, user_id)).fetchone()
    if not n:
        raise LookupError("Notiz nicht gefunden")
    if n["mark_time"] is not None:
        try:
            item = _item(n["book_id"])
            with listened._client_for(user_id) as http:
                r = http.delete(f"/api/me/item/{item}/bookmark/{int(n['mark_time'])}")
                if r.status_code not in (200, 404):
                    r.raise_for_status()
        except Exception as exc:  # noqa: BLE001 — die Notiz geht trotzdem weg; das Lesezeichen bleibt dann in Audiobookshelf
            log.info("Lesezeichen zur Notiz nicht gelöscht: %s", exc)
    c.execute("DELETE FROM note WHERE id=?", (note_id,))


def overview(user_id: int) -> dict:
    """Alle Lesezeichen (Audiobookshelf) und Notizen (ABW) des Benutzers, nach Buch gruppiert, neueste Bücher zuerst.
    Ein Lesezeichen, das zu einer Notiz gehört, erscheint nur einmal, als Notiz."""
    c = db.conn()
    books = {}

    def book(bid: int):
        if bid not in books:
            r = c.execute("SELECT b.id, b.title, b.author, b.sequence, b.abs_item_id, e.name series FROM book b"
                          " LEFT JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (bid,)).fetchone()
            if not r:
                return None
            books[bid] = {"book_id": r["id"], "title": r["title"], "author": r["author"], "series": r["series"],
                          "sequence": r["sequence"], "cover": f"/api/cover/{r['abs_item_id']}" if r["abs_item_id"] else None,
                          "entries": [], "latest": ""}
        return books[bid]

    linked = set()
    for n in c.execute("SELECT * FROM note WHERE user_id=? ORDER BY time", (user_id,)):
        b = book(n["book_id"])
        if not b:
            continue
        b["entries"].append({"kind": "note", "id": n["id"], "time": n["time"], "quote": n["quote"] or "", "text": n["text"] or "",
                             "created": n["created"]})
        b["latest"] = max(b["latest"], n["created"])
        if n["mark_time"] is not None:
            linked.add((n["book_id"], int(n["mark_time"])))
    marks_ok = True
    try:
        with listened._client_for(user_id) as http:
            mine = http.get("/api/me").raise_for_status().json()
    except (listened.NeedLogin, httpx.HTTPError, ConnectionError):
        mine, marks_ok = {}, False
    items = {r["abs_item_id"]: r["id"] for r in c.execute("SELECT id, abs_item_id FROM book WHERE owned=1 AND abs_item_id IS NOT NULL")}
    for m in mine.get("bookmarks") or []:
        bid, t = items.get(m.get("libraryItemId")), _num(m.get("time"))
        if bid is None or t is None or (bid, int(t)) in linked:
            continue
        b = book(bid)
        if not b:
            continue
        created = m.get("createdAt")
        at = datetime.fromtimestamp(created / 1000, timezone.utc).isoformat() if isinstance(created, (int, float)) else ""
        b["entries"].append({"kind": "bookmark", "time": t, "title": str(m.get("title") or "")[:MARK_TITLE], "created": at})
        b["latest"] = max(b["latest"], at)
    out = []
    for b in books.values():
        b["entries"].sort(key=lambda e: e["time"])
        out.append(b)
    out.sort(key=lambda b: b["latest"], reverse=True)
    return {"books": out, "bookmarks_ok": marks_ok,
            "notes": sum(1 for b in out for e in b["entries"] if e["kind"] == "note"),
            "bookmarks": sum(1 for b in out for e in b["entries"] if e["kind"] == "bookmark")}


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def _chapters(user_id: int, abs_item: str | None) -> list[tuple[float, str]]:
    """Kapitelanfänge eines Buchs aus Audiobookshelf; leer, wenn es keine gibt oder Audiobookshelf nicht antwortet."""
    if not abs_item:
        return []
    try:
        with listened._client_for(user_id) as http:
            it = http.get(f"/api/items/{abs_item}").raise_for_status().json()
    except (listened.NeedLogin, httpx.HTTPError, ConnectionError, ValueError):
        return []
    out = [(_num(ch.get("start")), str(ch.get("title") or "")) for ch in (it.get("media") or {}).get("chapters") or []]
    return sorted((st, title) for st, title in out if st is not None)


def chapter_at(chapters: list[tuple[float, str]], time: float) -> str | None:
    title = None
    for start, name in chapters:
        if start > time + 0.5:
            break
        title = name
    return title or None


def markdown(user_id: int, book_id: int | None = None) -> str:
    """Export für Notizen-Apps (Obsidian): je Buch eine Überschrift, darunter jede Stelle mit Zeit, Kapitel, Zitat, Notiz
    und einem Link, der in ABW an dieser Stelle weiterspielt (nur mit eingetragener öffentlicher Adresse von ABW)."""
    from . import config
    from .i18n import tr
    data = overview(user_id)
    base = (config.PUBLIC_URL or "").rstrip("/")
    c = db.conn()
    lines = [f"# {tr('Lesezeichen & Notizen')}", ""]
    for b in data["books"]:
        if book_id and b["book_id"] != book_id:
            continue
        head = b["title"] + (f" ({b['series']} {b['sequence']})" if b["series"] and b["sequence"] else "")
        lines += [f"## {head}"] + ([f"*{b['author']}*"] if b["author"] else []) + [""]
        row = c.execute("SELECT abs_item_id FROM book WHERE id=?", (b["book_id"],)).fetchone()
        chapters = _chapters(user_id, row["abs_item_id"] if row else None)
        for e in b["entries"]:
            at = clock(e["time"])
            if base:
                at = f"[{at}]({base}/weiterhoeren/{b['book_id']}?t={int(e['time'])})"
            ch = chapter_at(chapters, e["time"])
            where = f"**{at}**" + (f" · {ch}" if ch else "")
            if e["kind"] == "note":
                lines.append(f"- {where}" + (f" {e['text']}" if e["text"] else ""))
                if e["quote"]:
                    lines.append(f"  > {e['quote']}")
            else:
                lines.append(f"- {where} {e['title']}")
        lines.append("")
    return "\n".join(lines)
