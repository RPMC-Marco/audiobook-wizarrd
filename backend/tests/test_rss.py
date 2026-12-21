"""Neue Releases der Indexer gegen fehlende Bände: nur protokollieren, eingeschaltet die Suche vorziehen."""
from abw import db, rss


def _setup(monkeypatch, entries):
    db.init()
    c = db.conn()
    for t in ("rss_seen", "rss_hit"):
        c.execute(f"DELETE FROM {t}")
    c.execute("DELETE FROM book WHERE title LIKE 'Rss%'")
    c.execute("DELETE FROM edition WHERE norm='rsssagaen'")
    c.execute("DELETE FROM series WHERE norm='rsssaga'")
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Rss Saga', 'rsssaga')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, monitored) VALUES(?, 'en', 'Rss Saga', 'rsssagaen', 1)", (sid,)).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, owned, runtime_min, asin) VALUES(?, 'en', 'Rss Saga 1', 'Will Wight', '1', 1, 1, 600, 'B0RSSRSS01')", (eid,))
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, owned, runtime_min, release_date) VALUES(?, 'en', 'Rss Saga 2', 'Will Wight', '2', 2, 0, 600, '2026-01-01')", (eid,)).lastrowid
    monkeypatch.setattr(rss, "latest", lambda: (entries, []))
    return c, bid


ENTRIES = [
    {"guid": "rss-1", "title": "Will Wight - Rss Saga 2 (Unabridged) M4B", "indexer": "ix", "size": 400_000_000, "_source": "usenet"},
    {"guid": "rss-2", "title": "Ganz anderes Buch - Irgendwer", "indexer": "ix", "size": 300_000_000, "_source": "usenet"},
]


def test_protokolliert_nur_und_liest_jeden_eintrag_einmal(monkeypatch):
    c, bid = _setup(monkeypatch, ENTRIES)
    out = rss.run()
    assert "nur protokolliert" in out
    hit = c.execute("SELECT * FROM rss_hit").fetchall()
    assert [(h["guid"], h["book_id"], h["action"]) for h in hit] == [("rss-1", bid, "log")]
    assert c.execute("SELECT next_search FROM book_search WHERE book_id=?", (bid,)).fetchone() is None
    assert "keine neuen" in rss.run()  # zweiter Lauf: schon gelesen
    ov = rss.overview()
    assert ov["mode"] == "log" and ov["items"][0]["book_title"] == "Rss Saga 2"


def test_eingeschaltet_kommt_der_band_nach_vorn(monkeypatch):
    c, bid = _setup(monkeypatch, ENTRIES)
    from abw import tasks
    asked = []
    monkeypatch.setattr(tasks, "request", lambda key: asked.append(key))
    db.set_setting("rss_mode", "on")
    try:
        rss.run()
    finally:
        db.set_setting("rss_mode", "log")
    hit = c.execute("SELECT verdict, action FROM rss_hit WHERE book_id=?", (bid,)).fetchone()
    assert tuple(hit) == ("sicher", "queued") and asked == ["auto"]
    assert c.execute("SELECT next_search FROM book_search WHERE book_id=?", (bid,)).fetchone()[0]


def test_ausgeschaltet_liest_nichts(monkeypatch):
    _setup(monkeypatch, ENTRIES)
    monkeypatch.setattr(rss, "latest", lambda: (_ for _ in ()).throw(AssertionError("darf nicht lesen")))
    db.set_setting("rss_mode", "off")
    try:
        assert "ausgeschaltet" in rss.run()
    finally:
        db.set_setting("rss_mode", "log")
