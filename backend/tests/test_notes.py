"""Notizen an Sätzen mit Lesezeichen in Audiobookshelf, Übersicht und Export; Hörstände sichern und wiederherstellen."""
import json

from fastapi.testclient import TestClient

from abw import api, db, notes, progress_backup


class _Resp:
    def __init__(self, data=None, status=200):
        self.data, self.status_code = data, status
    def json(self):
        return self.data
    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            raise httpx.HTTPStatusError("x", request=None, response=None)
        return self


class _Abs:
    """Audiobookshelf mit Hörständen und Lesezeichen im Speicher."""
    me: dict = {}
    calls: list = []
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get(self, path, params=None):
        return _Resp(json.loads(json.dumps(self.me)))
    def post(self, path, json=None):
        self.calls.append(("post", path, json))
        item = path.split("/")[4]
        self.me.setdefault("bookmarks", []).append({"libraryItemId": item, "time": json["time"], "title": json["title"], "createdAt": 1_766_000_000_000})
        return _Resp({})
    def patch(self, path, json=None):
        self.calls.append(("patch", path, json)); return _Resp({})
    def delete(self, path):
        self.calls.append(("delete", path)); return _Resp({})


def _setup(monkeypatch):
    db.init()
    c = db.conn()
    c.execute("DELETE FROM note")
    c.execute("DELETE FROM book WHERE abs_item_id LIKE 'nt-%'")
    a = c.execute("INSERT INTO book(lang, title, author, owned, abs_item_id, asin) VALUES('de', 'Notizbuch', 'Autorin', 1, 'nt-a', 'B0NOTE0001')").lastrowid
    b = c.execute("INSERT INTO book(lang, title, owned, abs_item_id) VALUES('de', 'Zweites', 1, 'nt-b')").lastrowid
    _Abs.me = {"username": "tester", "mediaProgress": [], "bookmarks": []}
    _Abs.calls = []
    monkeypatch.setattr(notes.listened, "_client_for", lambda uid: _Abs())
    return c, a, b


def test_notiz_mit_lesezeichen_uebersicht_und_export(monkeypatch):
    c, a, b = _setup(monkeypatch)
    _Abs.me["bookmarks"] = [{"libraryItemId": "nt-b", "time": 90.0, "title": "Wichtig", "createdAt": 1_765_000_000_000}]
    r = notes.add(1, a, 3725.4, "  Es war einmal   ein Satz. ", "Schöner Anfang")
    assert r["bookmark"] and _Abs.calls[0] == ("post", "/api/me/item/nt-a/bookmark", {"time": 3725, "title": "📝 Schöner Anfang"})
    # Lange Notizen werden für Audiobookshelf gekürzt
    assert len(notes.mark_title("x" * 500, "")) == notes.MARK_TITLE
    o = notes.overview(1)
    # Das Lesezeichen der Notiz erscheint nur einmal, als Notiz
    assert o["notes"] == 1 and o["bookmarks"] == 1
    first = next(x for x in o["books"] if x["book_id"] == a)
    assert first["entries"] == [{"kind": "note", "id": r["id"], "time": 3725.4, "quote": "Es war einmal ein Satz.", "text": "Schöner Anfang",
                                 "created": first["entries"][0]["created"]}]
    md = notes.markdown(1)
    assert "## Notizbuch" in md and "- **1:02:05** Schöner Anfang" in md and "  > Es war einmal ein Satz." in md and "**0:01:30** Wichtig" in md
    notes.update(1, r["id"], "Neu")
    assert c.execute("SELECT text FROM note WHERE id=?", (r["id"],)).fetchone()[0] == "Neu"
    notes.delete(1, r["id"])
    assert _Abs.calls[-1] == ("delete", "/api/me/item/nt-a/bookmark/3725")
    assert not c.execute("SELECT 1 FROM note").fetchone()


def test_export_mit_kapitel_und_link_zum_weiterhoeren(monkeypatch):
    c, a, b = _setup(monkeypatch)
    _Abs.me["media"] = {"chapters": [{"start": 0, "title": "Prolog"}, {"start": 3600, "title": "Kapitel 12"}, {"start": 4000, "title": "Kapitel 13"}]}
    notes.add(1, a, 3725.4, "Ein Satz.", "Merken")
    monkeypatch.setattr(notes.listened, "_client_for", lambda uid: _Abs())
    from abw import config
    monkeypatch.setattr(config, "PUBLIC_URL", "https://abw.example/")
    md = notes.markdown(1, a)
    assert f"- **[1:02:05](https://abw.example/weiterhoeren/{a}?t=3725)** · Kapitel 12 Merken" in md
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    assert "- **1:02:05** · Kapitel 12 Merken" in notes.markdown(1, a)


def test_notizen_api(monkeypatch):
    c, a, b = _setup(monkeypatch)
    client = TestClient(api.app)
    assert client.post(f"/api/player/book/{a}/notes", json={"time": 10, "quote": "", "text": ""}).status_code == 400
    nid = client.post(f"/api/player/book/{a}/notes", json={"time": 10, "quote": "Satz.", "text": "Notiz"}).json()["id"]
    assert client.get("/api/notes").json()["notes"] == 1
    r = client.get("/api/notes/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and "Notiz" in r.text
    assert client.delete(f"/api/notes/{nid}").json() == {"ok": True}
    assert client.delete(f"/api/notes/{nid}").status_code == 404


def test_hoerstaende_sichern_und_nur_neuere_uebernehmen(monkeypatch):
    c, a, b = _setup(monkeypatch)
    _Abs.me["mediaProgress"] = [
        {"libraryItemId": "nt-a", "currentTime": 600, "duration": 3600, "isFinished": False, "lastUpdate": 2000},
        {"libraryItemId": "nt-b", "currentTime": 100, "duration": 3600, "isFinished": False, "lastUpdate": 5000}]
    _Abs.me["bookmarks"] = [{"libraryItemId": "nt-a", "time": 30, "title": "Alt"}]
    data = progress_backup.export(1)
    assert data["format"] == "abw-progress" and data["user"] == "tester"
    assert {x["item"]: x["time"] for x in data["books"]} == {"nt-a": 600, "nt-b": 100}
    # Danach: auf dem Server hat sich A zurückgesetzt (älter), B wurde woanders weitergehört (neuer als die Sicherung)
    _Abs.me["mediaProgress"] = [
        {"libraryItemId": "nt-a", "currentTime": 0, "duration": 3600, "isFinished": False, "lastUpdate": 1000},
        {"libraryItemId": "nt-b", "currentTime": 900, "duration": 3600, "isFinished": False, "lastUpdate": 9000}]
    _Abs.me["bookmarks"] = []
    # Vom Gerät: offline gehörter Stand von B, neuer als der Server
    data["device"] = [{"bookId": b, "currentTime": 1500, "updatedAt": 12000}]
    p = progress_backup.restore(1, data)
    assert {x["book_id"]: x["to_time"] for x in p["changes"]} == {a: 600, b: 1500}
    assert [x["source"] for x in sorted(p["changes"], key=lambda x: x["book_id"])] == ["server", "device"]
    assert p["bookmarks"] == [{"book_id": a, "title": "Notizbuch", "time": 30, "label": "Alt"}] and not _Abs.calls
    # Übernehmen, aber nur A
    progress_backup.restore(1, data, apply=True, only=[a])
    assert ("patch", "/api/me/progress/nt-a", {"currentTime": 600, "isFinished": False}) in _Abs.calls
    assert not any(x[1] == "/api/me/progress/nt-b" for x in _Abs.calls)
    assert ("post", "/api/me/item/nt-a/bookmark", {"time": 30, "title": "Alt"}) in _Abs.calls
    # Fremde Datei
    import pytest
    with pytest.raises(ValueError):
        progress_backup.restore(1, {"format": "anders"})


def test_hoerstaende_api(monkeypatch):
    c, a, b = _setup(monkeypatch)
    _Abs.me["mediaProgress"] = [{"libraryItemId": "nt-a", "currentTime": 60, "duration": 3600, "isFinished": True, "lastUpdate": 2000}]
    client = TestClient(api.app)
    r = client.get("/api/me/progress/export")
    assert r.status_code == 200 and "abw-hoerstaende-" in r.headers["content-disposition"]
    assert client.post("/api/me/progress/restore", json={"data": {"format": "x"}}).status_code == 400
    assert client.post("/api/me/progress/restore", json={"data": r.json()}).json()["changes"] == []
