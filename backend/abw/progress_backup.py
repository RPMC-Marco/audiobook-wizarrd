"""Hörstände sichern und wiederherstellen: eine JSON-Datei mit Stand, «fertig» und Lesezeichen aller Bücher des Benutzers
aus Audiobookshelf. Die Android-App hängt beim Sichern die noch nicht übertragenen, offline gehörten Stände an.
Beim Wiederherstellen zeigt ABW zuerst eine Vorschau und übernimmt nur Stände, die neuer sind als der in Audiobookshelf.
Fehlende Lesezeichen kommen dazu, vorhandene bleiben unverändert."""
from datetime import datetime, timezone

from . import db, listened

FORMAT = "abw-progress"
VERSION = 1
MIN_SHIFT = 30  # Sekunden; kleinere Unterschiede gelten als gleicher Stand
MAX_BOOKS = 20000


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def export(user_id: int) -> dict:
    c = db.conn()
    with listened._client_for(user_id) as http:
        mine = http.get("/api/me").raise_for_status().json()
    rows = {r["abs_item_id"]: r for r in c.execute("SELECT id, asin, title, author, abs_item_id FROM book WHERE abs_item_id IS NOT NULL")}
    marks: dict[str, list] = {}
    for m in mine.get("bookmarks") or []:
        t = _num(m.get("time"))
        if t is not None and m.get("libraryItemId"):
            marks.setdefault(m["libraryItemId"], []).append({"time": t, "title": str(m.get("title") or "")[:200]})
    books = []
    for p in mine.get("mediaProgress") or []:
        item = p.get("libraryItemId")
        if not item or p.get("episodeId"):
            continue
        r = rows.get(item)
        books.append({"item": item, "book_id": r["id"] if r else None, "asin": r["asin"] if r else None,
                      "title": r["title"] if r else "", "author": r["author"] if r else "",
                      "time": _num(p.get("currentTime")) or 0, "duration": _num(p.get("duration")) or 0,
                      "finished": bool(p.get("isFinished")), "updated": _num(p.get("lastUpdate")) or 0,
                      "bookmarks": marks.pop(item, [])})
    for item, ms in marks.items():
        r = rows.get(item)
        books.append({"item": item, "book_id": r["id"] if r else None, "asin": r["asin"] if r else None,
                      "title": r["title"] if r else "", "author": r["author"] if r else "", "time": None, "duration": 0,
                      "finished": False, "updated": 0, "bookmarks": ms})
    return {"format": FORMAT, "version": VERSION, "exported": datetime.now(timezone.utc).isoformat(),
            "user": (mine.get("username") or "")[:100], "books": books}


def _candidates(data: dict) -> dict[int, dict]:
    """Je Buch der neueste Stand aus der Datei: Einträge vom Server und offline Gehörtes vom Gerät."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("Keine Sicherung der Hörstände von ABW")
    c = db.conn()
    by_item = {r["abs_item_id"]: r["id"] for r in c.execute("SELECT id, abs_item_id FROM book WHERE owned=1 AND abs_item_id IS NOT NULL")}
    by_asin = {r["asin"]: r["id"] for r in c.execute("SELECT id, asin FROM book WHERE owned=1 AND abs_item_id IS NOT NULL AND asin IS NOT NULL")}
    owned = set(by_item.values())
    out: dict[int, dict] = {}

    def take(bid, time, finished, updated, source, bookmarks=()):
        if bid not in owned:
            return
        cur = out.setdefault(bid, {"time": None, "finished": False, "updated": 0, "source": "", "bookmarks": []})
        cur["bookmarks"] += [b for b in bookmarks if isinstance(b, dict) and _num(b.get("time")) is not None][:500]
        if time is not None and updated >= cur["updated"]:
            cur.update(time=time, finished=finished, updated=updated, source=source)

    for b in (data.get("books") or [])[:MAX_BOOKS]:
        if not isinstance(b, dict):
            continue
        bid = by_item.get(b.get("item")) or by_asin.get(b.get("asin"))
        take(bid, _num(b.get("time")), bool(b.get("finished")), _num(b.get("updated")) or 0, "server", b.get("bookmarks") or [])
    for d in (data.get("device") or [])[:MAX_BOOKS]:
        if not isinstance(d, dict) or type(d.get("bookId")) is not int:
            continue
        time = _num(d.get("currentTime"))
        take(d["bookId"], time, bool(d.get("finished")), _num(d.get("updatedAt")) or 0, "device")
    return out


def restore(user_id: int, data: dict, apply: bool = False, only: list[int] | None = None) -> dict:
    """Vorschau (apply=False) oder Übernahme: Stände, die neuer sind als in Audiobookshelf und sich unterscheiden,
    und fehlende Lesezeichen."""
    cand = _candidates(data)
    c = db.conn()
    with listened._client_for(user_id) as http:
        mine = http.get("/api/me").raise_for_status().json()
        prog = {p.get("libraryItemId"): p for p in mine.get("mediaProgress") or [] if not p.get("episodeId")}
        have_marks = {(m.get("libraryItemId"), int(_num(m.get("time")) or 0)) for m in mine.get("bookmarks") or []}
        changes, marks, older = [], [], 0
        for bid, v in cand.items():
            r = c.execute("SELECT b.id, b.title, b.abs_item_id, e.name series, b.sequence FROM book b"
                          " LEFT JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (bid,)).fetchone()
            item = r["abs_item_id"]
            p = prog.get(item) or {}
            now_time, now_done = _num(p.get("currentTime")) or 0, bool(p.get("isFinished"))
            if v["time"] is not None:
                # Bei zwei fertigen Ständen zählt die Position nicht
                differs = v["finished"] != now_done or (not now_done and abs(v["time"] - now_time) >= MIN_SHIFT)
                if differs and v["updated"] > (_num(p.get("lastUpdate")) or 0):
                    changes.append({"book_id": bid, "title": r["title"], "series": r["series"], "sequence": r["sequence"],
                                    "from_time": now_time, "to_time": v["time"], "from_finished": now_done,
                                    "to_finished": v["finished"], "updated": v["updated"], "source": v["source"], "item": item})
                elif differs:
                    older += 1
            seen = set()
            for m in v["bookmarks"]:
                key = (item, int(_num(m["time"])))
                if key in have_marks or key in seen:
                    continue
                seen.add(key)
                marks.append({"book_id": bid, "title": r["title"], "time": int(_num(m["time"])), "label": str(m.get("title") or "")[:200], "item": item})
        if apply:
            pick = set(only) if only is not None else None
            for ch in changes:
                if pick is not None and ch["book_id"] not in pick:
                    continue
                body = {"currentTime": ch["to_time"], "isFinished": ch["to_finished"]}
                http.patch(f"/api/me/progress/{ch['item']}", json=body).raise_for_status()
            for m in marks:
                if pick is not None and m["book_id"] not in pick:
                    continue
                http.post(f"/api/me/item/{m['item']}/bookmark", json={"time": m["time"], "title": m["label"] or "Lesezeichen"}).raise_for_status()
    for x in changes + marks:
        x.pop("item", None)
    return {"changes": changes, "bookmarks": marks, "older": older, "applied": apply}
