"""Abbild der Wiedergabelisten in Audiobookshelf.

ABW gibt den Ton an: Je Liste und Bibliothek legt es eine Playlist im Konto des Benutzers an (Audiobookshelf trennt Playlists nach
Bibliothek) und stellt Inhalt, Reihenfolge und Namen bei jedem Abgleich wieder her. Hat jemand dort etwas geändert, wird es
überschrieben und der Benutzer beim nächsten Öffnen darauf hingewiesen. Angefasst werden nur Playlists, die ABW selbst angelegt
hat (Tabelle playlist_abs); alle anderen bleiben unberührt und erscheinen nicht in ABW.

Audiobookshelf löscht leere Playlists von selbst. ABW legt sie neu an, sobald wieder etwas darauf steht."""
import json
import threading
import time

import httpx

from . import db, i18n, libraries, lists, listened, toread

FULL_EVERY = 30 * 60  # alle Benutzer; dazwischen nur, wer gerade etwas geändert hat
_dirty: set[int] = set()
_lock = threading.Lock()
_last_full = 0.0


def touch(user_id: int) -> None:
    """Liste geändert: gleich übertragen."""
    if db.setting("auto_abs_lists") != "1":
        return
    from . import tasks
    with _lock:
        _dirty.add(user_id)
    tasks.request("abs_lists", now=True)


def wanted(user_id: int) -> dict[tuple[int, str], tuple[str, list[str]]]:
    """Soll-Zustand: (Liste, Bibliothek) -> (Name, Bücher in Reihenfolge)."""
    out: dict[tuple[int, str], tuple[str, list[str]]] = {}
    ctx = None
    for x in lists.rows(user_id):
        if not x["mirror"]:
            continue
        ctx = ctx or toread._ctx(user_id)
        for b in toread.volumes(user_id, x, ctx):
            lib = libraries.lib_of(b)
            if not lib:
                continue
            _, items = out.setdefault((x["id"], lib), (x["name"] or lists.default_name(), []))
            if b["abs_item_id"] not in items:
                items.append(b["abs_item_id"])
    return out


def _items(ids: list[str]) -> dict:
    return {"items": [{"libraryItemId": i} for i in ids]}


def sync_user(user_id: int, http) -> tuple[int, bool]:
    """Ein Konto abgleichen. Liefert (geänderte Playlists, Änderung von aussen erkannt)."""
    c = db.conn()
    want = wanted(user_id)
    have = {p["id"]: p for p in http.get("/api/playlists").raise_for_status().json()["playlists"]}
    known = {(r["list_id"], r["library"]): dict(r) for r in c.execute("SELECT * FROM playlist_abs WHERE user_id=?", (user_id,))}
    n, outside = 0, False

    def keep(key, abs_id, name, ids):
        c.execute("INSERT OR REPLACE INTO playlist_abs(user_id, list_id, library, abs_id, name, items) VALUES(?,?,?,?,?,?)",
                  (user_id, *key, abs_id, name, json.dumps(ids)))

    for key, k in known.items():
        p = have.get(k["abs_id"])
        sent = json.loads(k["items"])
        # Aus der Bibliothek verschwundene Bücher nimmt Audiobookshelf selbst heraus: keine Änderung von Hand
        alive = [i for i in sent if c.execute("SELECT 1 FROM book WHERE abs_item_id=? AND owned=1", (i,)).fetchone()]
        now = [x["libraryItemId"] for x in p["items"]] if p else []
        if [i for i in now if i in alive or i not in sent] != alive or (p and p["name"] != k["name"]):
            outside = True
        if key not in want:  # Liste gelöscht, leer oder nicht mehr abgebildet
            if p:
                http.delete(f"/api/playlists/{k['abs_id']}").raise_for_status()
                n += 1
            c.execute("DELETE FROM playlist_abs WHERE user_id=? AND list_id=? AND library=?", (user_id, *key))
    for key, (name, ids) in want.items():
        k = known.get(key)
        p = have.get(k["abs_id"]) if k else None
        if not p:
            r = http.post("/api/playlists", json={"name": name, "libraryId": key[1], **_items(ids)}).raise_for_status().json()
            keep(key, r["id"], name, ids)
            n += 1
            continue
        url, now, changed = f"/api/playlists/{p['id']}", [x["libraryItemId"] for x in p["items"]], False
        add, drop = [i for i in ids if i not in now], [i for i in now if i not in ids]
        # Zuerst hinzufügen: eine zwischendurch leere Playlist würde Audiobookshelf löschen
        if add:
            http.post(url + "/batch/add", json=_items(add)).raise_for_status()
            changed = True
        if drop:
            http.post(url + "/batch/remove", json=_items(drop)).raise_for_status()
            changed = True
        body = {} if p["name"] == name else {"name": name}
        if [i for i in now if i in ids] + add != ids:
            body |= _items(ids)
        if body:
            http.patch(url, json=body).raise_for_status()
            changed = True
        n += changed
        keep(key, p["id"], name, ids)
    if outside:
        c.execute("INSERT OR REPLACE INTO playlist_note(user_id, at) VALUES(?,?)", (user_id, lists._now()))
    return n, outside


def _lang() -> str:
    """Sprache für den Namen der Standardliste: dieselbe wie für Benachrichtigungen."""
    lang = db.setting("notify_lang")
    return lang if lang in i18n.LANGS else "en"


def run(progress=lambda msg: None) -> str:
    from . import tasks
    global _last_full
    if db.setting("auto_abs_lists") != "1":
        return "Listen in Audiobookshelf sind ausgeschaltet"
    with _lock:
        only, full = set(_dirty), not _dirty or time.time() - _last_full > FULL_EVERY
        _dirty.clear()
    if full:
        _last_full = time.time()
    c = db.conn()
    who = [r[0] for r in c.execute("SELECT DISTINCT user_id FROM playlist ORDER BY user_id") if full or r[0] in only]
    who += [r[0] for r in c.execute("SELECT DISTINCT user_id FROM playlist_abs") if full and r[0] not in who]
    who.sort(key=lambda u: u not in only)
    n = users = login = failed = 0
    while who:
        # Wer gerade etwas geändert hat, kommt zuerst dran, auch mitten in einem langen Durchgang
        with _lock:
            fresh = set(_dirty)
            _dirty.clear()
        if fresh:
            who = [*fresh, *(u for u in who if u not in fresh)]
            tasks._state["abs_lists"]["queued"] = False
        uid = who.pop(0)
        try:
            if not listened.status(uid)["can"]:
                login += 1
                continue
            progress(f"Listen von Benutzer {uid}")
            token = i18n.lang.set(_lang())
            try:
                with listened._client_for(uid) as http:
                    n += sync_user(uid, http)[0]
            finally:
                i18n.lang.reset(token)
            users += 1
        except (listened.NeedLogin, LookupError):
            login += 1
        except (httpx.HTTPError, ConnectionError, KeyError, ValueError):
            failed += 1  # ein Konto darf die anderen nicht aufhalten; der nächste Lauf versucht es wieder
    return (f"{n} Listen in Audiobookshelf angepasst, {users} Konten geprüft" + (f", {login} ohne gültige Anmeldung" if login else "")
            + (f", {failed} mit Fehler" if failed else ""))
