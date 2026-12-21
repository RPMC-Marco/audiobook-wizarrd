"""Tagespensum: Rest, Minuten pro Tag und heute Gehörtes für ein Buch oder eine Serie bis zu einem Zieldatum."""
from datetime import timedelta

import pytest

from abw import db, goals, toread


@pytest.fixture
def c(monkeypatch):
    db.init()
    c = db.conn()
    for t in ("book", "edition", "series", "listen_goal", "user_progress", "listen_session", "user"):
        c.execute(f"DELETE FROM {t}")
    c.execute("INSERT INTO user(id, name, hash, created, abs_user_id) VALUES(1,'max','x','2026','absmax')")
    monkeypatch.setattr(toread, "pace", lambda uid: 40.0)
    yield c
    c.execute("DELETE FROM user")  # sonst verlangen spätere Tests eine Anmeldung


def _today():
    return goals._today()


def test_standardmaessig_ausgeblendet(c):
    assert goals.shown(1) is False
    goals.set_shown(1, True)
    assert goals.shown(1) is True


def test_buch_pensum_rechnet_heute_gehoertes_nicht_heraus(c):
    bid = c.execute("INSERT INTO book(lang, title, runtime_min, owned, abs_item_id) VALUES('de','Buch',600,1,'it1')").lastrowid
    c.execute("INSERT INTO user_progress(user_id, book_id, progress) VALUES(1,?,0.5)", (bid,))  # 300 min übrig
    # heute 30 min im Buch weiter (Position), bei doppeltem Tempo nur 15 min Uhrzeit
    c.execute("INSERT INTO listen_session(id, abs_user_id, item_id, day, started, updated, seconds, pos_start, pos_end)"
              " VALUES('s1','absmax','it1',?,'x','x',900,1000,2800)", (_today().isoformat(),))
    goals.put(1, "book", bid, (_today() + timedelta(days=4)).isoformat())  # heute + 4 = 5 Tage
    g = goals.status(1)[0]
    assert g["left_min"] == 300 and g["today_min"] == 30 and g["days"] == 5
    assert g["daily_min"] == 66  # (300 + 30) / 5
    assert g["on_track"] is False and g["pace_min"] == 40


def test_serie_zaehlt_ungehoerte_baende_der_zuletzt_gehoerten_fassung(c):
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Saga','saga')").lastrowid
    en = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "Saga", "saga")).lastrowid
    de = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "de", "Saga", "saga")).lastrowid
    for e, n in ((en, 3), (de, 2)):
        for i in range(1, n + 1):
            c.execute("INSERT INTO book(edition_id, lang, title, seq, runtime_min, owned) VALUES(?,?,?,?,120,1)", (e, "x", f"B{i}", i))
    first_de = c.execute("SELECT id FROM book WHERE edition_id=? AND seq=1", (de,)).fetchone()[0]
    c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished, updated) VALUES(1,?,1,1,'2026-12-01')", (first_de,))
    goals.put(1, "series", sid, (_today() + timedelta(days=1)).isoformat())
    g = goals.status(1)[0]
    assert g["title"] == "Saga" and g["books_left"] == 1 and g["left_min"] == 120 and g["daily_min"] == 60


def test_vergangenes_datum_abgelehnt_und_ziel_entfernen(c):
    bid = c.execute("INSERT INTO book(lang, title, runtime_min, owned) VALUES('de','Buch',60,1)").lastrowid
    with pytest.raises(ValueError):
        goals.put(1, "book", bid, (_today() - timedelta(days=1)).isoformat())
    goals.put(1, "book", bid, _today().isoformat())
    assert goals.status(1)[0]["daily_min"] == 60
    goals.remove(1, "book", bid)
    assert goals.status(1) == []
