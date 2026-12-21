"""Eigene Regale auf «Hören»: Reihen nach Regeln, je Benutzer gespeichert.

Ein Regal hat Regeln aus Feld, Bedingung und Wert («Laufzeit · unter · 6 h», «Hörstand · ist · nicht angefangen»),
dazu «alle» oder «eine» muss passen und eine Sortierung. Gezählt werden die Bücher im Bestand, die der Benutzer in
Audiobookshelf sieht. Beispiele: «Kurz für unterwegs», «Angefangen, seit 30 Tagen nicht gehört», «Gelesen von …»,
«Hörspiele, nächste ungehörte Folge».
"""
import json
import random
from datetime import datetime, timedelta, timezone

from . import db

PER_SHELF = 30
MAX_SHELVES = 20
MAX_RULES = 8

# Feld -> (Art, erlaubte Bedingungen)
FIELDS = {
    "runtime": ("number", ("lt", "gt")),         # Stunden
    "state": ("enum", ("is", "not")),            # unstarted, started, finished
    "lang": ("enum", ("is", "not")),
    "narrator": ("text", ("has", "not_has")),
    "author": ("text", ("has", "not_has")),
    "series": ("text", ("has", "not_has")),
    "drama": ("bool", ("is",)),                  # Hörspiel-Fassung
    "next": ("bool", ("is",)),                   # erster ungehörter Band seiner Serie
    "heard_days": ("number", ("gt", "lt")),      # zuletzt gehört vor … Tagen
    "added_days": ("number", ("lt", "gt")),      # hinzugefügt vor … Tagen
}
SORTS = ("added", "title", "short", "long", "heard", "random")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean(body: dict) -> dict:
    """Eingaben prüfen; unbekannte Felder und Bedingungen lehnt ABW ab."""
    name = " ".join(str(body.get("name") or "").split())[:60]
    if not name:
        raise ValueError("Name fehlt")
    rules = []
    for r in (body.get("rules") or [])[:MAX_RULES]:
        f, op, v = r.get("field"), r.get("op"), r.get("value")
        if f not in FIELDS or op not in FIELDS[f][1]:
            raise ValueError(f"Unbekannte Regel: {f} {op}")
        kind = FIELDS[f][0]
        if kind == "number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError("Zahl erwartet") from None
        elif kind == "bool":
            v = bool(v)
        else:
            v = str(v or "").strip()[:100]
            if not v:
                raise ValueError("Wert fehlt")
        rules.append({"field": f, "op": op, "value": v})
    if not rules:
        raise ValueError("Mindestens eine Regel")
    match = "any" if body.get("match") == "any" else "all"
    sort = body.get("sort") if body.get("sort") in SORTS else "added"
    return {"name": name, "rules": rules, "match": match, "sort": sort}


def save(user_id: int, body: dict, shelf_id: int | None = None) -> int:
    v = clean(body)
    c = db.conn()
    if shelf_id is None:
        if c.execute("SELECT COUNT(*) FROM shelf WHERE user_id=?", (user_id,)).fetchone()[0] >= MAX_SHELVES:
            raise ValueError("Zu viele Regale")
        pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM shelf WHERE user_id=?", (user_id,)).fetchone()[0]
        return c.execute("INSERT INTO shelf(user_id, name, rules, match, sort, position, created) VALUES(?,?,?,?,?,?,?)",
                         (user_id, v["name"], json.dumps(v["rules"], ensure_ascii=False), v["match"], v["sort"], pos, _now())).lastrowid
    if not c.execute("UPDATE shelf SET name=?, rules=?, match=?, sort=? WHERE id=? AND user_id=?",
                     (v["name"], json.dumps(v["rules"], ensure_ascii=False), v["match"], v["sort"], shelf_id, user_id)).rowcount:
        raise LookupError("Regal nicht gefunden")
    return shelf_id


def delete(user_id: int, shelf_id: int) -> None:
    db.conn().execute("DELETE FROM shelf WHERE id=? AND user_id=?", (shelf_id, user_id))


def order(user_id: int, ids: list[int]) -> None:
    c = db.conn()
    for i, sid in enumerate(ids, 1):
        c.execute("UPDATE shelf SET position=? WHERE id=? AND user_id=?", (i, sid, user_id))


def _books(user_id: int) -> list[dict]:
    """Bücher im Bestand mit allem, was die Regeln brauchen."""
    from . import api
    c = db.conn()
    hide = api.hidden_for(user_id)[1]
    rows = c.execute(
        "SELECT b.id, b.title, b.author, b.narrator, b.lang, b.runtime_min, b.added_at, b.release_date, b.abs_item_id, b.sequence,"
        " b.seq, b.edition_id, e.name series, e.series_id, e.drama, e.variant, p.progress, p.finished, p.updated heard"
        " FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
        " LEFT JOIN user_progress p ON p.book_id=b.id AND p.user_id=?"
        " WHERE b.owned=1 AND b.abs_item_id IS NOT NULL", (user_id,)).fetchall()
    books = [dict(r) for r in rows if r["id"] not in hide]
    # Erster ungehörter Band je Fassung (nach Bandnummer)
    first: dict[int, tuple] = {}
    for b in books:
        if b["edition_id"] and not b["finished"] and b["seq"] is not None:
            k = (b["seq"], b["id"])
            if b["edition_id"] not in first or k < first[b["edition_id"]]:
                first[b["edition_id"]] = k
    for b in books:
        b["state"] = "finished" if b["finished"] else "started" if (b["progress"] or 0) > 0.005 else "unstarted"
        b["is_drama"] = bool(b["drama"]) or (b["variant"] or "") in ("Hörspiel", "BBC-Hörspiel", "GraphicAudio")
        b["is_next"] = bool(b["edition_id"]) and first.get(b["edition_id"], (None, None))[1] == b["id"]
    return books


def _days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t) / timedelta(days=1)


def _test(b: dict, r: dict) -> bool:
    f, op, v = r["field"], r["op"], r["value"]
    if f == "runtime":
        x = (b["runtime_min"] or 0) / 60
        return x < v if op == "lt" else x > v
    if f in ("heard_days", "added_days"):
        x = _days(b["heard"] if f == "heard_days" else b["added_at"])
        if x is None:
            return False
        return x > v if op == "gt" else x < v
    if f == "state":
        return (b["state"] == v) == (op == "is")
    if f == "lang":
        return (b["lang"] == v) == (op == "is")
    if f in ("narrator", "author", "series"):
        has = db.norm(v) in db.norm(b[f] or "")
        return has if op == "has" else not has
    if f == "drama":
        return b["is_drama"] == v
    if f == "next":
        return b["is_next"] == v
    return False


def _sort(books: list[dict], how: str) -> list[dict]:
    if how == "title":
        return sorted(books, key=lambda b: ((b["series"] or b["title"]).lower(), b["seq"] or 0, b["title"].lower()))
    if how in ("short", "long"):
        return sorted(books, key=lambda b: b["runtime_min"] or 0, reverse=how == "long")
    if how == "heard":
        return sorted(books, key=lambda b: b["heard"] or "", reverse=True)
    if how == "random":
        rnd = random.Random(datetime.now().date().isoformat())  # gleiche Reihenfolge den ganzen Tag
        out = list(books)
        rnd.shuffle(out)
        return out
    return sorted(books, key=lambda b: b["added_at"] or "", reverse=True)


def apply(books: list[dict], rules: list[dict], match: str, sort: str) -> list[dict]:
    pick = all if match == "all" else any
    return _sort([b for b in books if pick(_test(b, r) for r in rules)], sort)


def _card(b: dict) -> dict:
    return {"id": b["id"], "title": b["title"], "series": b["series"], "sequence": b["sequence"], "author": b["author"],
            "cover": f"/api/cover/{b['abs_item_id']}", "runtime_min": b["runtime_min"], "progress": b["progress"],
            "finished": bool(b["finished"])}


def listing(user_id: int) -> list[dict]:
    c = db.conn()
    shelves = c.execute("SELECT * FROM shelf WHERE user_id=? ORDER BY position, id", (user_id,)).fetchall()
    if not shelves:
        return []
    books = _books(user_id)
    out = []
    for s in shelves:
        rules = json.loads(s["rules"])
        hits = apply(books, rules, s["match"], s["sort"])
        out.append({"id": s["id"], "name": s["name"], "rules": rules, "match": s["match"], "sort": s["sort"],
                    "total": len(hits), "books": [_card(b) for b in hits[:PER_SHELF]]})
    return out


def preview(user_id: int, body: dict) -> dict:
    v = clean({**body, "name": body.get("name") or "Vorschau"})
    hits = apply(_books(user_id), v["rules"], v["match"], v["sort"])
    return {"total": len(hits), "books": [_card(b) for b in hits[:12]]}
