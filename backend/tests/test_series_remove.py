"""Serie entfernen: ohne Bücher direkt, mit Büchern nur auf ausdrücklichen Wunsch und über den Papierkorb."""
import pytest
from fastapi import HTTPException

from abw import abs as abs_mod
from abw import api, config, db


def _series(c, name, owned):
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (name, db.norm(name))).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin) VALUES(?,?,?,?,?)",
                    (sid, "en", name, db.norm(name), name)).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, title, owned) VALUES(?,?,?,?)", (eid, "en", name, owned))
    return sid


def test_removes_series_without_owned_books():
    db.init()
    c = db.conn()
    sid = _series(c, "Remove Test", 0)
    assert api.remove_series(sid)["ok"]
    assert not c.execute("SELECT 1 FROM series WHERE id=?", (sid,)).fetchone()
    assert not c.execute("SELECT 1 FROM edition WHERE series_id=?", (sid,)).fetchone()


def test_keeps_series_with_owned_books():
    db.init()
    c = db.conn()
    sid = _series(c, "Keep Test", 1)
    with pytest.raises(HTTPException) as err:
        api.remove_series(sid)
    assert err.value.status_code == 409
    assert c.execute("SELECT 1 FROM series WHERE id=?", (sid,)).fetchone()


class Audiobookshelf:
    def __init__(self):
        self.deleted = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def delete(self, path):
        self.deleted.append(path)
        return type("R", (), {"status_code": 200})()


@pytest.fixture
def lib(tmp_path, monkeypatch):
    root, trash = tmp_path / "lib", tmp_path / "trash"
    root.mkdir()
    server = Audiobookshelf()
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": root, "de": root})
    monkeypatch.setattr(config, "LIBRARY_TRASH", trash)
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    monkeypatch.setattr(abs_mod, "_client", lambda: server)
    db.init()
    c = db.conn()
    c.execute("UPDATE book SET owned=0, rel_path=NULL")  # Reste anderer Tests sperren keinen Ordner
    return c, root, trash, server


def _owned(c, root, sid, lang, rel, item):
    e = c.execute("SELECT id FROM edition WHERE series_id=? AND lang=?", (sid, lang)).fetchone()
    eid = e["id"] if e else c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin) VALUES(?,?,?,?,?)",
                                      (sid, lang, f"{rel} {sid}", db.norm(f"{rel} {sid}"), f"{lang}-{sid}")).lastrowid
    (root / rel).mkdir(parents=True, exist_ok=True)
    (root / rel / "a.mp3").write_bytes(b"x")
    return c.execute("INSERT INTO book(edition_id, lang, title, owned, rel_path, abs_item_id) VALUES(?,?,?,1,?,?)",
                     (eid, lang, rel, rel, item)).lastrowid


def _new(c, name):
    return c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (name, db.norm(name))).lastrowid


def test_moves_folders_to_trash_and_removes_the_chosen_language_only(lib):
    c, root, trash, server = lib
    sid = _new(c, "Zwei Sprachen")
    en = _owned(c, root, sid, "en", "Author/English 1", "item-en")
    de = _owned(c, root, sid, "de", "Autor/Deutsch 1", "item-de")
    out = api.remove_series(sid, api.SeriesRemove(langs=["en"], files=True))
    assert out["moved"] == 1 and not out["kept"] and not out["abs_failed"]
    assert not (root / "Author/English 1").exists() and list(trash.rglob("a.mp3"))
    assert (root / "Autor/Deutsch 1/a.mp3").exists()
    assert server.deleted == ["/api/items/item-en"]
    assert [r["id"] for r in c.execute("SELECT id FROM book WHERE id IN (?,?)", (en, de))] == [de]
    assert c.execute("SELECT 1 FROM series WHERE id=?", (sid,)).fetchone()
    assert c.execute("SELECT 1 FROM author_auto WHERE series_asin=?", (f"en-{sid}",)).fetchone()


def test_folder_shared_with_another_series_stays(lib):
    c, root, trash, server = lib
    sid, other = _new(c, "Weg"), _new(c, "Bleibt")
    mine = _owned(c, root, sid, "en", "Author/Shared", "item-1")
    _owned(c, root, other, "en", "Author/Shared", "item-2")
    out = api.remove_series(sid, api.SeriesRemove(files=True))
    assert out["moved"] == 0 and len(out["kept"]) == 1 and not server.deleted
    assert (root / "Author/Shared/a.mp3").exists() and not trash.exists()
    assert c.execute("SELECT 1 FROM book WHERE id=?", (mine,)).fetchone()


def test_running_download_blocks_everything(lib):
    c, root, trash, server = lib
    sid = _new(c, "Laeuft")
    bid = _owned(c, root, sid, "en", "Author/Busy", "item-b")
    c.execute("INSERT INTO download(book_id, source, state, release_title, guid, marker, created, updated) VALUES(?,'usenet','downloading','r','g-busy','abw-busy','x','x')", (bid,))
    with pytest.raises(HTTPException) as err:
        api.remove_series(sid, api.SeriesRemove(files=True))
    assert err.value.status_code == 409 and (root / "Author/Busy/a.mp3").exists()
    c.execute("DELETE FROM download WHERE book_id=?", (bid,))
