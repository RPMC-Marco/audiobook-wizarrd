"""Player: nächstes Buch nach dem Ende, Bewerten aus dem Player, geteilte Stelle als kurzer Ausschnitt."""
import subprocess

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from abw import api, config, db, player, toread


def _setup():
    db.init()
    c = db.conn()
    for t in ("playlist_item", "playlist", "toread", "toread_skip", "rating", "user_progress", "player_share", "book", "edition", "series"):
        c.execute(f"DELETE FROM {t}")
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Serie','serie')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, monitored) VALUES(?,?,?,?,1)", (sid, "en", "Serie", "serie")).lastrowid
    ids = [c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned, abs_item_id, rel_path) VALUES(?,?,?,?,?,1,?,?)",
                     (eid, "en", f"Band {n}", str(n), float(n), f"item{n}", f"Serie/Band {n}")).lastrowid for n in range(1, 4)]
    sid2 = c.execute("INSERT INTO series(name, norm) VALUES('Andere','andere')").lastrowid
    eid2 = c.execute("INSERT INTO edition(series_id, lang, name, norm, monitored) VALUES(?,?,?,?,1)", (sid2, "en", "Andere", "andere")).lastrowid
    other = c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned, abs_item_id) VALUES(?,?,?,?,?,1,?)",
                      (eid2, "en", "Andere 1", "1", 1.0, "itemO")).lastrowid
    return c, eid, eid2, ids, other


def test_naechster_band_dann_naechste_serie():
    c, eid, eid2, ids, other = _setup()
    toread.add(1, "edition", eid)
    toread.add(1, "edition", eid2)
    assert player.next_after(1, ids[0])["book_id"] == ids[1]
    # Warteschlange mitten in der Serie: erst die weiteren Bände, dann die andere Serie
    q = player.queue(1, ids[0])
    assert [x["book"]["id"] for x in q] == [ids[1], ids[2], other]
    assert [bool(x.get("next_series")) for x in q] == [False, False, True]
    # Band 2 schon gehört: weiter mit Band 3
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2026-11-20T00:00:00+00:00')", (ids[1],))
    assert player.next_after(1, ids[0])["book_id"] == ids[2]
    # Serienende: oberster Eintrag einer anderen Serie unter «Als Nächstes»
    for bid in ids:
        c.execute("INSERT OR REPLACE INTO user_progress VALUES(1,?,1,1,'2026-11-21T00:00:00+00:00')", (bid,))
    assert player.next_after(1, ids[2])["book_id"] == other
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2026-11-21T00:00:00+00:00')", (other,))
    assert player.next_after(1, other) is None


def test_bewerten_erst_wenn_fertig(monkeypatch):
    c, eid, eid2, ids, other = _setup()
    state = {"done": False}
    monkeypatch.setattr(player, "refresh_finished", lambda uid, bid: state["done"])
    client = TestClient(api.app)
    assert client.post(f"/api/player/book/{ids[0]}/rate", json={"stars": 4}).status_code == 409
    state["done"] = True
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2026-11-21T00:00:00+00:00')", (ids[0],))
    assert client.post(f"/api/player/book/{ids[0]}/rate", json={"stars": 4}).json() == {"ok": True}
    assert c.execute("SELECT stars FROM rating WHERE user_id=1 AND book_id=?", (ids[0],)).fetchone()[0] == 4
    assert client.post(f"/api/player/book/{ids[0]}/rate", json={"stars": 9}).status_code == 400


def test_geteilte_stelle_mit_ausschnitt(monkeypatch, tmp_path):
    c, eid, eid2, ids, other = _setup()
    folder = tmp_path / "Serie" / "Band 1"
    folder.mkdir(parents=True)
    for name in ("01.mp3", "02.mp3"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=20", str(folder / name)], check=True)
    monkeypatch.setitem(config.LIBRARY_ROOT, "en", tmp_path)

    class FakeAbs:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, path, params=None):
            class R:
                def raise_for_status(self): return self
                def json(self):
                    return {"media": {"audioFiles": [{"index": 1, "duration": 20, "metadata": {"relPath": "01.mp3"}},
                                                     {"index": 2, "duration": 20, "metadata": {"relPath": "02.mp3"}}]}}
            return R()
    monkeypatch.setattr(player.abs_mod, "_client", lambda: FakeAbs())
    client = TestClient(api.app)
    assert client.post("/api/player/share", json={"book_id": ids[0], "start": 25, "seconds": 2}).status_code == 422
    r = client.post("/api/player/share", json={"book_id": ids[0], "start": 25, "seconds": 6}).json()
    token = r["token"]
    assert r["path"] == f"/stelle/{token}"
    info = client.get(f"/api/player/share/{token}").json()
    assert info["title"] == "Band 1" and info["seconds"] == 6 and info["start"] == 25
    # Position 25 s liegt in der zweiten Datei bei 5 s
    path, local = player._file_at(c.execute("SELECT * FROM book WHERE id=?", (ids[0],)).fetchone(), 25)
    assert path.name == "02.mp3" and local == 5
    audio = client.get(f"/api/player/share/{token}/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg" and len(audio.content) > 1000
    # Kein Fortschritt und keine Bewertung beim Abspielen
    assert c.execute("SELECT COUNT(*) FROM user_progress").fetchone()[0] == 0
    assert client.get("/api/player/share/kurz").status_code == 404
    # Nach 30 Tagen abgelaufen
    c.execute("UPDATE player_share SET created='2020-01-01T00:00:00+00:00'")
    with pytest.raises(HTTPException):
        player.share_info(token)


class _Resp:
    def __init__(self, data=None, status=200, body=b""):
        self.data, self.status_code, self.body = data, status, body
        self.headers = {"content-length": str(len(body)), "accept-ranges": "bytes"} | ({"content-range": f"bytes 0-{len(body) - 1}/99"} if status == 206 else {})
    def raise_for_status(self): return self
    def json(self): return self.data
    def iter_bytes(self, chunk_size=0): yield self.body
    def close(self): pass


class _OfflineAbs:
    """Audiobookshelf für die Offline-Tests: ein Buch mit zwei Dateien."""
    calls: list = []
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def close(self): pass
    def get(self, path, params=None):
        if path == "/api/me":
            return _Resp({"id": "u1"})
        return _Resp({"libraryId": "lib1", "media": {"id": "m1", "duration": 100, "metadata": {"title": "Band 1", "authorName": "A"},
                      "chapters": [{"start": 0, "end": 50, "title": "Eins"}],
                      "tracks": [{"index": 1, "startOffset": 0, "duration": 60, "mimeType": "audio/mpeg", "contentUrl": "/api/items/item1/file/111", "metadata": {"size": 600}},
                                 {"index": 2, "startOffset": 60, "duration": 40, "mimeType": "audio/mpeg", "contentUrl": "/api/items/item1/file/222", "metadata": {"size": 400}}]}})
    def post(self, path, json=None):
        self.calls.append(("post", path, json)); return _Resp({})
    def patch(self, path, json=None):
        self.calls.append(("patch", path, json)); return _Resp({})
    def build_request(self, method, path, headers=None):
        return (path, headers)
    def send(self, req, stream=False):
        self.calls.append(("send",) + req); return _Resp(status=206 if req[1] else 200, body=b"abc")


def test_offline_plan_und_download(monkeypatch):
    c, eid, eid2, ids, other = _setup()
    toread.add(1, "edition", eid)
    toread.add(1, "edition", eid2)
    # Mitten in der Serie mit nur zwei weiteren Bänden: dazu der erste Band der nächsten Serie
    plan = player.offline_plan(1, ids[0])
    assert [b["book_id"] for b in plan["books"]] == [ids[0], ids[1], ids[2], other]
    assert [b["role"] for b in plan["books"]] == ["current", "series", "series", "next_series"]
    assert plan["next"] == ids[1] and plan["series"] == sorted({f"e{eid}", f"e{eid2}"})
    # Ohne laufendes Buch: der nächste Band aus To Read; ein fertiges Buch zählt nicht mehr als aktuell
    assert player.offline_plan(1, None)["current"] == ids[0]
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2026-11-20T00:00:00+00:00')", (ids[0],))
    assert player.offline_plan(1, ids[0])["current"] == ids[1]
    assert player.offline_plan(1, ids[1], [ids[0], ids[2]])["finished"] == [ids[0]]

    monkeypatch.setattr(player.listened, "_client_for", lambda uid: _OfflineAbs())
    client = TestClient(api.app)
    m = client.get(f"/api/player/book/{ids[0]}/download").json()
    assert m["size"] == 1000 and m["series_key"] == f"e{eid}" and len(m["chapters"]) == 1
    assert [t["url"] for t in m["tracks"]] == [f"/api/player/book/{ids[0]}/file/1", f"/api/player/book/{ids[0]}/file/2"]
    _OfflineAbs.calls = []
    r = client.get(f"/api/player/book/{ids[0]}/file/2", headers={"Range": "bytes=1-"})
    assert r.status_code == 206 and r.content == b"abc"
    assert _OfflineAbs.calls[-1] == ("send", "/api/items/item1/file/222", {"Range": "bytes=1-"})
    assert client.get(f"/api/player/book/{ids[0]}/file/9").status_code == 404
    assert client.get(f"/api/player/book/{ids[0]}/file/1", headers={"Range": "bytes=-5"}).status_code == 400
    # Kennung je Datei: Fortsetzen nur, wenn sich die Datei nicht geändert hat
    assert r.headers["etag"] == '"222-400-0"'
    assert client.get(f"/api/player/book/{ids[0]}/file/2", headers={"Range": "bytes=1-", "If-Match": '"222-400-0"'}).status_code == 206
    assert client.get(f"/api/player/book/{ids[0]}/file/2", headers={"Range": "bytes=1-", "If-Match": '"222-999-0"'}).status_code == 412
    _OfflineAbs.calls = []
    client.get(f"/api/player/book/{ids[0]}/file/2", headers={"Range": "bytes=1-", "If-Range": '"alt"'})
    assert _OfflineAbs.calls[-1] == ("send", "/api/items/item1/file/222", {})
    # Fassung des Buchs: gleich im Download und im Plan, neu nach geänderten Dateien
    v = m["version"]
    assert player.offline_plan(1, ids[0], [ids[0]])["versions"] == {str(ids[0]): v}
    c.execute("UPDATE book SET size=12345 WHERE id=?", (ids[0],))
    assert player.offline_plan(1, ids[0], [ids[0]])["versions"][str(ids[0])] != v


def test_offline_gehoertes_nachtragen(monkeypatch):
    c, eid, eid2, ids, other = _setup()
    monkeypatch.setattr(player.listened, "_client_for", lambda uid: _OfflineAbs())
    monkeypatch.setattr(player, "refresh_finished", lambda uid, bid: True)
    client = TestClient(api.app)
    _OfflineAbs.calls = []
    body = {"session": "abw-" + "a1" * 10, "startTime": 10, "currentTime": 70, "timeListened": 60,
            "startedAt": 1_764_000_000_000, "updatedAt": 1_764_000_060_000}
    assert client.post(f"/api/player/book/{ids[0]}/offline", json=body).json() == {"ok": True}
    kind, path, s = _OfflineAbs.calls[0]
    assert path == "/api/session/local" and s["libraryItemId"] == "item1" and s["libraryId"] == "lib1"
    assert s["userId"] == "u1" and s["timeListening"] == 60 and s["currentTime"] == 70 and s["playMethod"] == 3
    assert len(_OfflineAbs.calls) == 1
    # Buchende offline: zusätzlich als fertig melden
    assert client.post(f"/api/player/book/{ids[0]}/offline", json=body | {"finished": True}).status_code == 200
    assert _OfflineAbs.calls[-1] == ("patch", "/api/me/progress/item1", {"isFinished": True})
    assert client.post(f"/api/player/book/{ids[0]}/offline", json=body | {"session": "fremd-" + "x" * 20}).status_code == 400


class _SessionsAbs(_OfflineAbs):
    def get(self, path, params=None):
        assert path == "/api/me/item/listening-sessions/item1"
        return _Resp({"total": 3, "sessions": [
            {"id": "s1", "startTime": 50000.5, "currentTime": 51073, "timeListening": 1073, "startedAt": 1_764_000_000_000,
             "updatedAt": 1_764_001_073_000, "deviceInfo": {"clientName": "AudioBook Wizarrd Android"}, "playMethod": 3},
            {"id": "s2", "startTime": 51073, "currentTime": 51080, "timeListening": 7, "startedAt": 1_764_002_000_000, "updatedAt": 1_764_002_007_000},
            {"id": "s3", "startTime": 52000, "currentTime": 53000, "timeListening": 990, "startedAt": 1_764_090_000_000,
             "updatedAt": 1_764_091_000_000, "mediaPlayer": "html5", "playMethod": 0}]})


def test_hoersitzungen_mit_anfang_und_ende(monkeypatch):
    c, eid, eid2, ids, other = _setup()
    monkeypatch.setattr(player.listened, "_client_for", lambda uid: _SessionsAbs())
    r = TestClient(api.app).get(f"/api/player/book/{ids[0]}/sessions").json()["sessions"]
    # neueste zuerst, kurzes Antippen fällt weg
    assert [s["id"] for s in r] == ["s3", "s1"]
    assert r[1] == {"id": "s1", "start": 50000.5, "end": 51073, "listened": 1073, "started_at": 1_764_000_000_000,
                    "updated_at": 1_764_001_073_000, "client": "AudioBook Wizarrd Android", "app": True}
    assert r[0]["app"] is False and r[0]["client"] == "html5"


def test_player_settings_gehoeren_zum_konto():
    """Sprungweiten und Schlaf-Timer gelten auf allen Geräten, nicht nur im Browser, in dem sie gesetzt wurden."""
    db.init()
    db.conn().execute("UPDATE user SET player_settings=NULL WHERE id=1")
    db.conn().execute("DELETE FROM setting WHERE key='player_settings'")
    client = TestClient(api.app)
    assert client.get("/api/auth/state").json()["player_settings"] is None
    r = client.put("/api/player/settings", json={"sleepMinutes": 45, "skipBack": 15, "fade": False,
                                                 "night": {"enabled": True, "from": "22:00", "to": "05:00", "mode": "smart"},
                                                 "fremd": "x", "liste": [1]})
    assert r.json()["player_settings"] == {"sleepMinutes": 45, "skipBack": 15, "fade": False,
                                           "night": {"enabled": True, "from": "22:00", "to": "05:00", "mode": "smart"}}
    assert client.get("/api/auth/state").json()["player_settings"]["sleepMinutes"] == 45
    assert client.put("/api/player/settings", json={"night": {"x": "y" * 5000}}).status_code == 400


def test_device_info_from_app_headers():
    from abw import player as player_mod
    info = player_mod.device_info({"x-abw-app": "2.19", "x-abw-manufacturer": "samsung", "x-abw-model": "SM-S928B"}, "1")
    assert info == {"clientName": "AudioBook Wizarrd Android", "clientVersion": "2.19", "manufacturer": "samsung", "model": "SM-S928B"}
    # ohne App-Version (Browser, ältere App) bleibt die feste Kennzahl, fremde Zeichen fallen weg
    assert player_mod.device_info({}, "2") == {"clientName": "AudioBook Wizarrd Android", "clientVersion": "2"}
    assert "model" not in player_mod.device_info({"x-abw-app": "2.19", "x-abw-model": "<script>"}, "1")


def test_listen_fuer_android_auto():
    c, eid, eid2, ids, other = _setup()
    c.execute("UPDATE book SET runtime_min=100, author='Ann Author, Bob Co'")
    toread.add(1, "edition", eid)
    toread.add(1, "edition", eid2)
    c.execute("INSERT INTO user_progress VALUES(1,?,0.25,0,'2026-11-20T00:00:00+00:00')", (ids[0],))
    c.execute("INSERT INTO user_progress VALUES(1,?,0.5,0,'2026-11-22T00:00:00+00:00')", (other,))
    s = player.shelf(1)
    # Weiterhören: zuletzt gehörtes zuerst, mit Restzeit; Als Nächstes ohne die schon angefangenen
    assert [x["book_id"] for x in s["continue"]] == [other, ids[0]]
    assert s["continue"][1]["min_left"] == 75 and s["continue"][1]["author"] == "Ann Author"
    assert s["continue"][1]["cover"] == "/api/cover/item1"
    assert other not in [x["book_id"] for x in s["next"]] and ids[0] not in [x["book_id"] for x in s["next"]]
    r = TestClient(api.app).get("/api/player/shelf")
    assert r.status_code == 200 and set(r.json()) == {"continue", "next"}
