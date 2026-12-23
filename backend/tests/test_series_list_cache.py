"""Serienliste: fertig gepackt auf dem Server, neu berechnet nur nach einer Änderung."""
import gzip
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from abw import api, db


@pytest.fixture
def serie():
    db.init()
    api._LISTS.clear()
    c = db.conn()
    n = c.execute("SELECT COALESCE(MAX(id),0)+1 FROM series").fetchone()[0]
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (f"Vorrat {n}", f"vorrat{n}")).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "de", f"Vorrat {n}", f"vorrat{n}")).lastrowid
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, owned) VALUES(?,?,?,?,1)", (eid, "de", "Der erste Band", "A. Autor")).lastrowid
    return sid, bid


def liste(sid):
    return next((s for s in json.loads(gzip.decompress(api._series_packed(None)[1])) if s["id"] == sid), None)


def test_titel_der_baende_sind_dabei(serie):
    assert liste(serie[0])["titles"] == ["Der erste Band"]


def test_neu_berechnet_nur_nach_aenderung(serie, monkeypatch):
    calls = []
    real = api.load
    monkeypatch.setattr(api, "load", lambda *a, **k: calls.append(1) or real(*a, **k))
    sid, bid = serie
    c = db.conn()
    liste(sid), liste(sid)
    assert len(calls) == 1
    c.execute("UPDATE book SET title=title WHERE id=?", (bid,))  # derselbe Wert: keine Änderung
    liste(sid)
    assert len(calls) == 1
    c.execute("UPDATE book SET title='Umbenannt' WHERE id=?", (bid,))
    assert liste(sid)["titles"] == ["Umbenannt"]
    assert len(calls) == 2
    c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished) VALUES(1,?,0.5,0)", (bid,))
    liste(sid)
    assert len(calls) == 3
    c.execute("DELETE FROM user_progress WHERE book_id=?", (bid,))
    liste(sid)
    assert len(calls) == 4


def test_fortschritt_eines_downloads_zaehlt_nicht(serie):
    c = db.conn()
    c.execute("INSERT INTO download(book_id, source, release_title, marker, state, created, updated) VALUES(?,'usenet','x','vorrat','downloading','','')", (serie[1],))
    n = db.list_rev()
    c.execute("UPDATE download SET progress=50 WHERE book_id=?", (serie[1],))
    assert db.list_rev() == n
    c.execute("UPDATE download SET state='review' WHERE book_id=?", (serie[1],))
    assert db.list_rev() == n + 1
    c.execute("DELETE FROM download WHERE book_id=?", (serie[1],))


def test_alles_gelesene_wird_beobachtet(serie):
    """Liest die Serienliste eine neue Tabelle oder Spalte, muss sie in LIST_TABLES stehen, sonst bliebe die Liste alt."""
    c = db.conn()
    uid = c.execute("INSERT INTO user(name, hash, role, abs_user_id, abs_libs, created) VALUES('vorrat','x','user','a','[\"\"]','')").lastrowid
    seen = set()
    fresh = sqlite3.connect(db.config.DB_PATH, isolation_level=None)
    fresh.row_factory = sqlite3.Row
    fresh.create_function("abw_order_seq", 1, db.order_seq, deterministic=True)
    fresh.set_authorizer(lambda act, a, b, *_: (seen.add((a, b)) if act == sqlite3.SQLITE_READ else None) or sqlite3.SQLITE_OK)
    api.abs_mod.reset_aliases()
    db._local.c = fresh
    try:
        api.series_cards(uid)
    finally:
        db._local.c = c
        fresh.close()
        c.execute("DELETE FROM user WHERE id=?", (uid,))
    views = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    assert ("book", "title") in seen
    missing = {(t, col) for t, col in seen if col and t not in views and not t.startswith("sqlite_")
               and (t not in db.LIST_TABLES or (db.LIST_TABLES[t] and col not in (*db.LIST_TABLES[t], "id")))}
    # own_downloads holt diese Spalten für die Serienseite mit; die Liste zeigt sie nicht
    assert missing == {("download", x) for x in ("progress", "release_title", "source")}


def test_liste_uebersetzt_sich_selbst(serie):
    """Die gepackte Liste geht an der Übersetzung aller Antworten vorbei und muss sie selbst mitbringen (GitHub #7)."""
    text = api.audible.NO_SERIES["single"]
    db.conn().execute("UPDATE edition SET sync_error=? WHERE series_id=?", (text, serie[0]))
    assert liste(serie[0])["editions"][0]["sync_error"] == text
    token = api.i18n.lang.set("en")
    try:
        assert liste(serie[0])["editions"][0]["sync_error"].startswith("Audible does not list")
    finally:
        api.i18n.lang.reset(token)


def test_antwort_gepackt_und_304(serie, monkeypatch):
    monkeypatch.setattr(api.auth, "enabled", lambda: False)
    monkeypatch.setattr(api, "external", lambda r: False)
    web = TestClient(api.app)
    r = web.get("/api/series", headers={"X-ABW-Lang": "de"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip" and any(s["id"] == serie[0] for s in r.json())
    again = web.get("/api/series", headers={"X-ABW-Lang": "de", "If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and not again.content
    plain = web.get("/api/series", headers={"X-ABW-Lang": "en", "Accept-Encoding": "identity"})
    assert plain.status_code == 200 and "content-encoding" not in plain.headers and any(s["id"] == serie[0] for s in plain.json())
