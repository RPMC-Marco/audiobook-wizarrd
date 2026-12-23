"""Wiedergabelisten je Benutzer. Die Einträge (Serien und Einzelbücher) verwaltet toread.py, hier geht es um die Listen selbst.

- Jeder Benutzer hat immer genau eine Standardliste. Sie steht beim Hinzufügen zuoberst, und was ABW von selbst einreiht,
  kommt auf sie. Ohne eigenen Namen heisst sie in der Sprache der Oberfläche «Meine Wiedergabeliste».
- «keep»: Gehörtes bleibt auf der Liste (sonst fällt es weg wie bisher).
- «timed»: Die Liste gilt nur von t_from bis t_to (volle Stunden, Ortszeit des Servers). Ausserhalb ist wieder die Standardliste aktuell.
- Aktuell ist die zuletzt gehörte Liste: zuletzt aus ihr gestartet oder, wenn danach anderswo gehört wurde, die Liste mit diesem Buch."""
from datetime import datetime, timezone

from . import db

DEFAULT_NAME = "Meine Wiedergabeliste"
MAX_LISTS = 30
FIELDS = ("name", "keep", "timed", "t_from", "t_to", "mirror")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def migrate(c) -> None:
    """Die frühere einzelne Liste (Tabelle toread) wird je Benutzer die Standardliste. Läuft einmal; die alte Tabelle bleibt
    unverändert stehen, damit eine ältere Version weiterhin mit ihr startet."""
    if c.execute("SELECT 1 FROM setting WHERE key='mig:lists'").fetchone():
        return
    for (uid,) in [tuple(r) for r in c.execute("SELECT DISTINCT user_id FROM toread").fetchall()]:
        lid = c.execute("INSERT INTO playlist(user_id, name, pos, std, created) VALUES(?,'',0,1,?)", (uid, _now())).lastrowid
        c.execute("INSERT OR IGNORE INTO playlist_item(list_id, user_id, kind, ref_id, pos, source, added)"
                  " SELECT ?, user_id, kind, ref_id, pos, source, added FROM toread WHERE user_id=?", (lid, uid))
    c.execute("INSERT INTO setting(key, value) VALUES('mig:lists', '1')")


def std(user_id: int) -> int:
    """Nummer der Standardliste; fehlt sie, wird sie angelegt."""
    c = db.conn()
    q = "SELECT id FROM playlist WHERE user_id=? AND std=1"
    r = c.execute(q, (user_id,)).fetchone()
    if not r:
        c.execute("INSERT OR IGNORE INTO playlist(user_id, name, pos, std, created) VALUES(?,'',0,1,?)", (user_id, _now()))
        r = c.execute(q, (user_id,)).fetchone()
    return r["id"]


def get(user_id: int, list_id: int | None) -> dict:
    """Eine eigene Liste; ohne Nummer die Standardliste."""
    r = db.conn().execute("SELECT * FROM playlist WHERE id=? AND user_id=?", (list_id or std(user_id), user_id)).fetchone()
    if not r:
        raise LookupError("Diese Liste gibt es nicht")
    return dict(r)


def rows(user_id: int) -> list[dict]:
    std(user_id)
    return [dict(r) for r in db.conn().execute("SELECT * FROM playlist WHERE user_id=? ORDER BY std DESC, pos, id", (user_id,))]


def in_time(x: dict, hour: int | None = None) -> bool:
    """Gilt die Liste gerade? Gleicher Beginn und gleiches Ende heisst rund um die Uhr."""
    if not x["timed"] or x["std"] or x["t_from"] == x["t_to"]:
        return True
    h = datetime.now().hour if hour is None else hour
    a, b = x["t_from"], x["t_to"]
    return a <= h < b if a < b else h >= a or h < b


def _utc(value: str | None) -> datetime:
    try:
        d = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def current(user_id: int, hour: int | None = None) -> int:
    c, all_ = db.conn(), rows(user_id)
    main = all_[0]["id"]
    if len(all_) == 1:
        return main
    by_id = {x["id"]: x for x in all_}
    best = max(all_, key=lambda x: _utc(x["played"]))
    heard = c.execute("SELECT p.book_id, p.updated, b.edition_id FROM user_progress p JOIN book b ON b.id=p.book_id WHERE p.user_id=?"
                      " AND (p.finished=1 OR p.progress>0) ORDER BY p.updated DESC LIMIT 1", (user_id,)).fetchone()
    if heard and _utc(heard["updated"]) > _utc(best["played"]):
        on = [r[0] for r in c.execute("SELECT list_id FROM playlist_item WHERE user_id=? AND ((kind='book' AND ref_id=?)"
                                      " OR (kind='edition' AND ref_id=?))", (user_id, heard["book_id"], heard["edition_id"]))]
        if on and not (best["played"] and best["id"] in on):
            best = by_id[main if main in on else min(on)]
    if not best["played"] and not heard:
        best = by_id[main]
    return best["id"] if in_time(best, hour) else main


def overview(user_id: int) -> dict:
    """Alle Listen mit Einstellungen und den Schlüsseln ihrer Einträge, dazu ob das Abbild in Audiobookshelf möglich ist."""
    from . import listened
    c = db.conn()
    keys: dict[int, list[str]] = {}
    for r in c.execute("SELECT list_id, kind, ref_id FROM playlist_item WHERE user_id=? ORDER BY pos", (user_id,)):
        keys.setdefault(r["list_id"], []).append(f"{r['kind'][0]}{r['ref_id']}")
    cur = current(user_id)
    note = c.execute("SELECT 1 FROM playlist_note WHERE user_id=?", (user_id,)).fetchone()
    st = listened.status(user_id)
    return {"lists": [{"id": x["id"], "name": x["name"], "std": bool(x["std"]), "keep": bool(x["keep"]), "timed": bool(x["timed"]),
                       "t_from": x["t_from"], "t_to": x["t_to"], "mirror": bool(x["mirror"]), "current": x["id"] == cur,
                       "keys": keys.get(x["id"], [])} for x in rows(user_id)],
            "changed_outside": bool(note), "mirror_on": db.setting("auto_abs_lists") == "1", "can_mirror": st["can"]}


def _clean(data: dict) -> dict:
    out = {k: v for k, v in data.items() if k in FIELDS and v is not None}
    if "name" in out:
        out["name"] = " ".join(str(out["name"]).split())[:60]
    for k in ("keep", "timed", "mirror"):
        if k in out:
            out[k] = int(bool(out[k]))
    for k in ("t_from", "t_to"):
        if k in out and not 0 <= int(out[k]) <= 23:
            raise ValueError("Die Uhrzeit ist ungültig")
    return out


def create(user_id: int, data: dict) -> int:
    d = _clean(data)
    if not d.get("name"):
        raise ValueError("Gib der Liste einen Namen")
    if len(rows(user_id)) >= MAX_LISTS:
        raise ValueError(f"Mehr als {MAX_LISTS} Listen gehen nicht")
    d = {"keep": 1, **d}
    c = db.conn()
    pos = c.execute("SELECT COALESCE(MAX(pos), 0)+1 FROM playlist WHERE user_id=?", (user_id,)).fetchone()[0]
    cols = ["user_id", "pos", "std", "created", *d]
    return c.execute(f"INSERT INTO playlist({','.join(cols)}) VALUES({','.join('?' * len(cols))})", (user_id, pos, 0, _now(), *d.values())).lastrowid


def update(user_id: int, list_id: int, data: dict) -> None:
    x, d, c = get(user_id, list_id), _clean(data), db.conn()
    if "name" in d and not d["name"] and not x["std"]:
        raise ValueError("Gib der Liste einen Namen")
    if data.get("std") and not x["std"]:
        old = std(user_id)
        if not get(user_id, old)["name"]:  # der Name aus der Übersetzung gilt nur für die Standardliste
            c.execute("UPDATE playlist SET name=? WHERE id=?", (default_name(), old))
        c.execute("UPDATE playlist SET std=0 WHERE user_id=?", (user_id,))
        c.execute("UPDATE playlist SET std=1 WHERE id=?", (list_id,))
    if d:
        c.execute(f"UPDATE playlist SET {', '.join(k + '=?' for k in d)} WHERE id=?", (*d.values(), list_id))


def default_name() -> str:
    from . import i18n
    return i18n.tr(DEFAULT_NAME)


def delete(user_id: int, list_id: int) -> None:
    if get(user_id, list_id)["std"]:
        raise ValueError("Die Standardliste lässt sich nicht löschen. Mach zuerst eine andere Liste zur Standardliste.")
    c = db.conn()
    # Unter der Nummer -Benutzer aufheben, was von ihr gehört wurde: Es soll nach dem Löschen nicht doch unter «Entdecken» zählen (elsewhere)
    c.execute("INSERT OR IGNORE INTO playlist_heard(list_id, user_id, book_id, at) SELECT -user_id, user_id, book_id, at FROM playlist_heard WHERE list_id=?", (list_id,))
    for t in ("playlist_item", "playlist_heard", "playlist_dismiss"):
        c.execute(f"DELETE FROM {t} WHERE list_id=?", (list_id,))
    c.execute("DELETE FROM playlist WHERE id=?", (list_id,))


def played(user_id: int, list_id: int) -> None:
    get(user_id, list_id)
    db.conn().execute("UPDATE playlist SET played=? WHERE id=?", (_now(), list_id))


def heard(user_id: int, book_ids) -> None:
    """Fertig gehörte Bücher der Liste zuordnen, auf der sie stehen; bei mehreren der zuletzt gespielten, sonst der Standardliste."""
    c, all_ = db.conn(), rows(user_id)
    last = max(all_, key=lambda x: _utc(x["played"]))
    for bid in book_ids:
        on = [r[0] for r in c.execute("SELECT i.list_id FROM playlist_item i JOIN book b ON b.id=? WHERE i.user_id=? AND"
                                      " ((i.kind='book' AND i.ref_id=b.id) OR (i.kind='edition' AND i.ref_id=b.edition_id))", (bid, user_id))]
        if on:
            lid = last["id"] if last["played"] and last["id"] in on else all_[0]["id"] if all_[0]["id"] in on else min(on)
            c.execute("INSERT OR IGNORE INTO playlist_heard(list_id, user_id, book_id, at) VALUES(?,?,?,?)", (lid, user_id, bid, _now()))


def elsewhere(user_id: int) -> set[int]:
    """Bücher, die nur über andere Listen als die Standardliste liefen: von dort fertig gehört, oder angefangen, seit ihr
    Eintrag nur dort steht. «Entdecken» und das Geschmacksprofil lassen sie weg (etwa Hörbücher zum Einschlafen)."""
    c, main = db.conn(), std(user_id)
    at: dict[int, set] = {}
    for r in c.execute("SELECT book_id, list_id FROM playlist_heard WHERE user_id=?", (user_id,)):
        at.setdefault(r["book_id"], set()).add(r["list_id"])
    out = {b for b, on in at.items() if main not in on}
    begun: dict[int, list] = {}
    for r in c.execute("SELECT p.book_id, p.updated, i.list_id, i.added FROM user_progress p JOIN book b ON b.id=p.book_id JOIN playlist_item i"
                       " ON i.user_id=p.user_id AND ((i.kind='book' AND i.ref_id=b.id) OR (i.kind='edition' AND i.ref_id=b.edition_id))"
                       " WHERE p.user_id=? AND p.finished=0 AND p.progress>0", (user_id,)):
        begun.setdefault(r["book_id"], []).append(r)
    return out | {b for b, rs in begun.items() if all(r["list_id"] != main for r in rs) and any(_utc(r["updated"]) >= _utc(r["added"]) for r in rs)}


def forget_user(user_id: int) -> None:
    c = db.conn()
    for t in ("playlist_item", "playlist", "playlist_abs", "playlist_note", "playlist_heard", "playlist_dismiss"):
        c.execute(f"DELETE FROM {t} WHERE user_id=?", (user_id,))
