"""Jahresrückblick: Kennzahlen aus dem Hörverlauf, Sprecher, abgeschlossene Serien."""
from datetime import date

import pytest

from abw import db, wrapped


def test_rueckblick():
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Rueckblick Serie', 'rueckblickserie')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?, 'en', 'Rueckblick Serie', 'rueckblickserieen')", (sid,)).lastrowid
    for i in (1, 2):
        c.execute("INSERT INTO book(edition_id, lang, title, author, narrator, sequence, owned, abs_item_id, runtime_min) VALUES(?, 'en', ?, 'Autor R', 'Sprecher S', ?, 1, ?, 600)",
                  (eid, f"Rueckblick {i}", str(i), f"rb-item-{i}"))
        c.execute("INSERT INTO listen_session(id, abs_user_id, username, item_id, day, started, updated, seconds) VALUES(?,?,?,?,?,?,?,?)",
                  (f"rb-s{i}", "rb-user", "Rb", f"rb-item-{i}", f"2025-0{i}-10", f"2025-0{i}-10T20:00:00+00:00", "x", 7200 * i))
        c.execute("INSERT INTO listen_progress(abs_user_id, item_id, progress, finished, finished_at) VALUES('rb-user', ?, 1, 1, ?)",
                  (f"rb-item-{i}", f"2025-0{i}-12T20:00:00+00:00"))
    try:
        assert wrapped.years("rb-user") == [2025]
        w = wrapped.build(2025, "rb-user", today=date(2026, 1, 5))
        assert w["hours"] == 6.0 and w["finished"] == 2 and w["complete"]
        assert w["top_narrators"][0]["name"] == "Sprecher S" and w["top_books"][0]["title"] == "Rueckblick 2"
        assert w["series_done"][0]["name"] == "Rueckblick Serie" and w["fastest"]["days"] == 3
        # Meistgehört nach Serien: beide Bände zusammen
        assert w["top_series"][0] == {"name": "Rueckblick Serie", "author": "Autor R", "hours": 6.0, "books": 2, "series": True, "item_id": "rb-item-2"}
    finally:
        c.execute("DELETE FROM listen_session WHERE abs_user_id='rb-user'")
        c.execute("DELETE FROM listen_progress WHERE abs_user_id='rb-user'")
        c.execute("DELETE FROM book WHERE edition_id=?", (eid,))


def _monat_setup(c):
    c.execute("DELETE FROM notification WHERE kind='recap'")
    uid = c.execute("INSERT INTO user(name, hash, role, created, abs_user_id) VALUES('rb-monat', 'x', 'user', 'x', 'rb-mon')").lastrowid
    c.execute("INSERT INTO book(lang, title, author, narrator, owned, abs_item_id, runtime_min) VALUES('de', 'Monatsbuch', 'Autor M', 'Sprecherin M', 1, 'rb-m1', 300)")
    bid = c.execute("SELECT id FROM book WHERE abs_item_id='rb-m1'").fetchone()[0]
    c.execute("INSERT INTO rating(user_id, book_id, stars, updated) VALUES(?, ?, 5, 'x')", (uid, bid))
    for i, (d, sec) in enumerate((("2026-10-30", 3600), ("2026-11-02", 5400), ("2026-11-20", 1800))):
        c.execute("INSERT INTO listen_session(id, abs_user_id, username, item_id, day, started, updated, seconds) VALUES(?,?,?,?,?,?,?,?)",
                  (f"rb-m{i}", "rb-mon", "Rbm", "rb-m1", d, f"{d}T19:00:00+00:00", "x", sec))
    c.execute("INSERT INTO listen_progress(abs_user_id, item_id, progress, finished, finished_at) VALUES('rb-mon', 'rb-m1', 1, 1, '2026-11-20T20:00:00+00:00')")
    return uid


def _monat_weg(c, uid):
    for sql in ("DELETE FROM listen_session WHERE abs_user_id='rb-mon'", "DELETE FROM listen_progress WHERE abs_user_id='rb-mon'",
                "DELETE FROM rating WHERE user_id=?", "DELETE FROM notification WHERE user_id=?", "DELETE FROM user WHERE id=?"):
        c.execute(sql, (uid,) if "?" in sql else ())
    c.execute("DELETE FROM book WHERE abs_item_id='rb-m1'")


def test_monatsrueckblick_und_collage_cover():
    db.init()
    c = db.conn()
    uid = _monat_setup(c)
    try:
        w = wrapped.build(2026, "rb-mon", today=date(2026, 12, 5), month=11)
        assert w["month"] == 11 and w["label"] == "November 2026" and w["complete"]
        assert w["hours"] == 2.0 and w["prev_hours"] == 1.0 and w["finished"] == 1
        assert len(w["months"]) == 30 and w["best_month"] is None and w["best_day"]["day"] == "2026-11-02"
        assert w["covers"] == [{"item_id": "rb-m1", "finished": True, "stars": 5}]
        assert wrapped.months("rb-mon") == ["2026-11", "2026-10"]
        # Laufender Monat ist nicht abgeschlossen, künftige gibt es nicht
        assert not wrapped.build(2026, "rb-mon", today=date(2026, 11, 25), month=11)["complete"]
        with pytest.raises(ValueError):
            wrapped.build(2027, "rb-mon", today=date(2026, 12, 5), month=1)
        with pytest.raises(ValueError):
            wrapped.build(2026, "rb-mon", today=date(2026, 12, 5), month=13)
    finally:
        _monat_weg(c, uid)


def test_meldung_zum_monatsrueckblick_einmal_am_monatsanfang():
    db.init()
    c = db.conn()
    uid = _monat_setup(c)
    try:
        assert wrapped.monthly(today=date(2026, 12, 10)) == 0  # nach dem 3. nicht mehr
        assert wrapped.monthly(today=date(2026, 12, 1)) == 1
        assert wrapped.monthly(today=date(2026, 12, 2)) == 0  # schon gemeldet
        n = c.execute("SELECT title, body, link FROM notification WHERE user_id=? AND kind='recap'", (uid,)).fetchone()
        assert n["title"] == "Dein Hörmonat November 2026" and n["link"] == "/rueckblick?jahr=2026&monat=11"
        assert n["body"].startswith("2,0 Stunden, 1 Bücher")
        # Abgeschaltet: keine Meldung
        c.execute("DELETE FROM notification WHERE user_id=?", (uid,))
        c.execute("INSERT INTO notify_pref(user_id, key, value) VALUES(?, 'off:recap', '1')", (uid,))
        assert wrapped.monthly(today=date(2026, 12, 1)) == 0
    finally:
        c.execute("DELETE FROM notify_pref WHERE user_id=?", (uid,))
        _monat_weg(c, uid)


def test_collage_ablegen_und_laden():
    from fastapi.testclient import TestClient
    from abw import api
    client = TestClient(api.app)
    assert client.post("/api/wrapped/image", content=b"kein bild").status_code == 400
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    url = client.post("/api/wrapped/image", content=png).json()["url"]
    r = client.get(url)
    assert r.status_code == 200 and r.content == png and "attachment" in r.headers["content-disposition"]
    assert client.get("/api/wrapped/image/unbekannt").status_code == 404
